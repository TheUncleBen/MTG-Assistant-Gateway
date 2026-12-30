from __future__ import annotations

import asyncio
import base64
import contextlib
import dataclasses
import gc
import hashlib
import ipaddress
import json
import os
import re
import secrets
import socket
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlencode, urlparse

import httpx
import pytest
from joserfc import jwt
from joserfc.jwk import OctKey, RSAKey
from mcp import Client
from mcp.server.lowlevel import Server
from mcp.server.mcpserver import MCPServer
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response
from starlette.routing import Route

from mtg_gateway import scan as scan_pkg
from mtg_gateway import theme
from mtg_gateway.app import create_app
from mtg_gateway.archidekt import ArchidektClient, Pacer
from mtg_gateway.clickguard import MIN_FORM_AGE, form_stamp
from mtg_gateway.config import Settings
from mtg_gateway.db import Database
from mtg_gateway.mf_proxy import MysticForgeProxy
from mtg_gateway.oidc import OIDCClient
from mtg_gateway.scan import scryfall as scan_scryfall

from . import parts as parts_of_the_suite
from . import reach
from .fake_archidekt import CARD_DB, FakeArchidekt
from .fake_mystic_forge import fake_mystic_forge
from .fake_scryfall import FakeScryfall

IDP = "https://idp.test/application/o/mtg"
GATEWAY = "https://mtg.test"
CLIENT_ID = "gateway-client"
CLIENT_SECRET = "gateway-secret-value"
ANDROID_BROWSER_UA = (
    "Mozilla/5.0 (Linux; Android 15; SM-S938U) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/130.0 Mobile Safari/537.36"
)


class FakeIdP:
    def __init__(self) -> None:
        self.key = RSAKey.generate_key(2048, parameters={"kid": "test-1", "alg": "RS256", "use": "sig"})
        self.user: dict[str, object] = {
            "sub": "user-1",
            "email": "alice@example.test",
            "name": "Alice",
            "preferred_username": "alice",
            "groups": ["mtg-users"],
        }
        self.pending: dict[str, dict[str, str]] = {}
        self.token_calls: list[dict[str, str]] = []
        self.id_token_claims: dict[str, object] = {}
        self.id_token_omit: set[str] = set()
        self.honours_prompt_login = True
        self.auth_time: int | None = None
        self.id_token_alg = "RS256"
        self.id_token_header: dict[str, object] = {}
        self.directory: dict[str, dict[str, object]] = {}
        self.disabled: set[str] = set()
        self.down = False
        self.access_tokens: dict[str, str] = {}
        self.refresh_tokens: dict[str, str] = {}
        self.userinfo_calls = 0
        self.userinfo_methods: list[str] = []
        self.access_token_pad = 0
        self.uploaded: dict[str, str] = {}
        self.picture_fetches = 0
        self.access_ttl: int | None = 300
        self.userinfo_omit: set[str] = set()
        self.refresh_id_token = False
        self.refresh_error: str | None = None
        self.userinfo_delay = 0.0
        self.token_status: int | None = None
        self.app = Starlette(
            routes=[
                Route("/application/o/mtg/.well-known/openid-configuration", self.discovery),
                Route("/application/o/authorize/", self.authorize),
                Route("/application/o/token/", self.token, methods=["POST"]),
                Route("/application/o/mtg/jwks/", self.jwks),
                Route("/application/o/userinfo/", self.userinfo, methods=["GET", "POST"]),
            ]
        )

    async def discovery(self, _req: Request) -> Response:
        return JSONResponse(
            {
                "issuer": IDP,
                "authorization_endpoint": "https://idp.test/application/o/authorize/",
                "token_endpoint": "https://idp.test/application/o/token/",
                "jwks_uri": f"{IDP}/jwks/",
                "userinfo_endpoint": "https://idp.test/application/o/userinfo/",
            }
        )

    async def authorize(self, req: Request) -> Response:
        q = dict(req.query_params)
        assert q["client_id"] == CLIENT_ID
        assert q["code_challenge_method"] == "S256"
        code = secrets.token_urlsafe(16)
        if (q.get("prompt") == "login" or q.get("max_age") == "0") and self.honours_prompt_login:
            self.auth_time = int(time.time())
        self.pending[code] = q
        return RedirectResponse(f"{q['redirect_uri']}?{urlencode({'code': code, 'state': q['state']})}", 302)

    async def token(self, req: Request) -> Response:
        form = {k: str(v) for k, v in (await req.form()).items()}
        authz = req.headers.get("authorization", "")
        if authz.startswith("Basic "):
            if "client_secret" in form:
                return JSONResponse({"error": "invalid_request"}, status_code=400)
            try:
                user, _, secret = base64.b64decode(authz[6:]).decode("ascii").partition(":")
            except ValueError:
                user = secret = ""
            form["_auth_method"] = "client_secret_basic"
            form.setdefault("client_id", unquote(user))
            ok = unquote(user) == CLIENT_ID and unquote(secret) == CLIENT_SECRET
        else:
            form["_auth_method"] = "client_secret_post"
            ok = form.get("client_id") == CLIENT_ID and form.get("client_secret") == CLIENT_SECRET
        self.token_calls.append(form)
        if self.token_status is not None:
            return JSONResponse({"error": "temporarily_unavailable"}, status_code=self.token_status)
        if self.down:
            return JSONResponse({"error": "temporarily_unavailable"}, status_code=503)
        if not ok:
            return JSONResponse({"error": "invalid_client"}, status_code=401)
        if form.get("grant_type") == "refresh_token":
            if self.refresh_error:
                return JSONResponse({"error": self.refresh_error}, status_code=401)
            sub = self.refresh_tokens.pop(form.get("refresh_token", ""), None)
            if sub is None or sub in self.disabled:
                return JSONResponse({"error": "invalid_grant"}, status_code=400)
            body = self._mint(sub, offline=True)
            if self.refresh_id_token:
                now = int(time.time())
                claims = {"iss": IDP, "aud": CLIENT_ID, "exp": now + 300, "iat": now, **self.directory[sub]}
                body["id_token"] = jwt.encode({"alg": "RS256", "kid": "test-1"}, claims, self.key)
            return JSONResponse(body)
        q = self.pending.pop(form.get("code", ""), None)
        if q is None:
            return JSONResponse({"error": "invalid_grant"}, status_code=400)
        now = int(time.time())
        claims = {
            "iss": IDP,
            "aud": CLIENT_ID,
            "exp": now + 300,
            "iat": now,
            "nonce": q["nonce"],
            **{k: v for k, v in self.user.items() if k not in self.id_token_omit},
            **self._uploaded_claims(str(self.user["sub"]), full=False),
            **({"auth_time": self.auth_time} if self.auth_time is not None else {}),
            **self.id_token_claims,
        }
        if self.id_token_alg == "HS256":
            id_token = jwt.encode({"alg": "HS256"}, claims, OctKey.import_key(CLIENT_SECRET))
        else:
            id_token = jwt.encode({"alg": "RS256", "kid": "test-1", **self.id_token_header}, claims, self.key)
        sub = str(self.user["sub"])
        self.directory[sub] = self.user
        body = self._mint(sub, offline="offline_access" in q.get("scope", "").split())
        return JSONResponse({**body, "id_token": id_token})

    def _mint(self, sub: str, *, offline: bool) -> dict[str, object]:
        access = f"idp-access-{secrets.token_urlsafe(8)}" + "x" * self.access_token_pad
        self.access_tokens[access] = sub
        body: dict[str, object] = {
            "access_token": access,
            "token_type": "Bearer",
            "expires_in": self.access_ttl,
        }
        if offline:
            refresh = f"idp-refresh-{secrets.token_urlsafe(8)}"
            self.refresh_tokens[refresh] = sub
            body["refresh_token"] = refresh
        return body

    async def jwks(self, _req: Request) -> Response:
        return JSONResponse({"keys": [self.key.as_dict(private=False)]})

    async def userinfo(self, req: Request) -> Response:
        self.userinfo_calls += 1
        if self.userinfo_delay:
            await asyncio.sleep(self.userinfo_delay)
        if self.down:
            return JSONResponse({"error": "temporarily_unavailable"}, status_code=503)
        token = req.headers.get("authorization", "").removeprefix("Bearer ")
        if len(token) > 8192:
            return Response("Request Header Or Cookie Too Large", status_code=400)
        if not token and req.method == "POST":
            token = parse_qs((await req.body()).decode()).get("access_token", [""])[0]
        self.userinfo_methods.append(req.method)
        sub = self.access_tokens.get(token)
        if sub is None or sub in self.disabled:
            return Response(status_code=401)
        info = self.directory.get(sub, self.user)
        full = req.query_params.get("mtg_picture") == "1"
        self.picture_fetches += full
        return JSONResponse(
            {k: v for k, v in info.items() if k not in self.userinfo_omit}
            | self._uploaded_claims(sub, full=full)
        )

    def _uploaded_claims(self, sub: str, *, full: bool) -> dict[str, str]:
        avatar = self.uploaded.get(sub)
        if not avatar:
            return {}
        if full:
            return {"mtg_picture": avatar}
        return {"mtg_picture_version": hashlib.sha256(avatar.encode()).hexdigest()[:16]}

    def set_groups(self, sub: str, groups: list[str]) -> None:
        self.directory[sub]["groups"] = list(groups)


def aged_stamp(settings: Settings, scope: str) -> str:
    return form_stamp(settings.session_secret, scope, now=time.time() - 2 * MIN_FORM_AGE)


def consent_stamp(settings: Settings, login_id: str) -> str:
    return aged_stamp(settings, f"consent:{login_id}")


def proposal_stamp(h: Harness, http: httpx.AsyncClient, pid: str) -> str:
    sid = next(c.value for c in http.cookies.jar if c.name.endswith("mtg_session") and c.value)
    sub = h.db.get_browser_session(sid)
    assert sub, "not signed in"
    return aged_stamp(h.settings, f"proposal:{sub}:{pid}")


def make_settings(tmp_path: Path, **over: object) -> Settings:
    from cryptography.fernet import Fernet

    base = dict(
        public_url=GATEWAY,
        oidc_issuer=IDP,
        oidc_client_id=CLIENT_ID,
        oidc_client_secret=CLIENT_SECRET,
        oidc_scopes="openid profile email offline_access",
        required_group=None,
        session_secret="s" * 48,
        fernet_key=Fernet.generate_key().decode(),
        data_dir=tmp_path / "data",
        backup_dir=tmp_path / "backups",
        backup_hour_utc=3,
        backup_keep_days=14,
        allowed_hosts=["mtg.test", "mtg.test:*"],
        update_check=False,
    )
    base.update(over)
    if "env_set" not in over:
        from mtg_gateway.config import MANAGED_SETTINGS

        base["env_set"] = frozenset(k for k in over if k in MANAGED_SETTINGS)
    return Settings(**base)


class Harness:
    def __init__(self, settings: Settings, idp: FakeIdP, **app_kw: object):
        self.settings = settings
        self.idp = idp
        self.db = Database(settings.db_path)
        idp_http = httpx.AsyncClient(transport=httpx.ASGITransport(app=idp.app), base_url="https://idp.test")
        self.oidc = OIDCClient(
            IDP, CLIENT_ID, CLIENT_SECRET, settings.callback_url, settings.oidc_scopes, http=idp_http
        )
        self.app = create_app(settings, db=self.db, oidc=self.oidc, **app_kw)
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url=GATEWAY)

    async def register(self, redirect_uri: str = "https://client.test/cb", **extra: object) -> dict:
        r = await self.http.post(
            "/register", json={"redirect_uris": [redirect_uri], "client_name": "t", **extra}
        )
        assert r.status_code == 201, r.text
        return r.json()

    async def start_login(
        self,
        client: dict,
        *,
        redirect_uri: str = "https://client.test/cb",
        resource: str | None = None,
        state: str = "cs1",
        scope: str | None = "mtg",
    ) -> tuple[httpx.Response, str]:
        from mtg_gateway.oidc import pkce_pair

        verifier, challenge = pkce_pair()
        params = {
            "client_id": client["client_id"],
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": state,
        }
        if scope is not None:
            params["scope"] = scope
        if resource:
            params["resource"] = resource
        r = await self.http.get("/authorize", params=params)
        return r, verifier

    async def approve(self, gateway_redirect: httpx.Response) -> httpx.Response:
        loc = gateway_redirect.headers["location"]
        if not loc.startswith(f"{GATEWAY}/authorize/confirm?"):
            return gateway_redirect
        login_id = parse_qs(urlparse(loc).query)["state"][0]
        page = await self.http.get("/authorize/confirm", params={"state": login_id})
        assert page.status_code == 200, page.text
        csrf = re.search(r"name='csrf' value='([0-9a-f]+)'", page.text).group(1)
        go = await self.http.post(
            "/authorize/confirm",
            data={
                "state": login_id,
                "csrf": csrf,
                "action": "approve",
                "shown": consent_stamp(self.settings, login_id),
            },
        )
        assert go.status_code == 303, go.text
        return go

    async def idp_leg(self, gateway_redirect: httpx.Response) -> str:
        gateway_redirect = await self.approve(gateway_redirect)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.idp.app)) as c:
            r = await c.get(gateway_redirect.headers["location"])
        assert r.status_code == 302
        return r.headers["location"]

    async def callback(self, url: str, *, with_cookie: bool = True) -> httpx.Response:
        parsed = urlparse(url)
        assert parsed.path == "/auth/callback"
        if with_cookie:
            return await self.http.get(f"{parsed.path}?{parsed.query}")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url=GATEWAY) as c:
            return await c.get(f"{parsed.path}?{parsed.query}")

    async def full_login(self, client: dict, **kw: object) -> tuple[str, str]:
        r, verifier = await self.start_login(client, **kw)
        assert r.status_code == 302, r.text
        cb = await self.idp_leg(r)
        r2 = await self.callback(cb)
        assert r2.status_code == 302, r2.text
        q = parse_qs(urlparse(r2.headers["location"]).query)
        assert q["state"] == ["cs1"]
        return q["code"][0], verifier

    async def token(self, client: dict, **form: str) -> httpx.Response:
        data = {"client_id": client["client_id"], "client_secret": client["client_secret"], **form}
        return await self.http.post("/token", data=data)

    async def tokens_for(self, client: dict, redirect_uri: str = "https://client.test/cb") -> dict:
        code, verifier = await self.full_login(client)
        r = await self.token(
            client,
            grant_type="authorization_code",
            code=code,
            code_verifier=verifier,
            redirect_uri=redirect_uri,
        )
        assert r.status_code == 200, r.text
        return r.json()

    async def mcp(
        self, token: str | None, method: str, params: dict | None = None, rid: int = 1
    ) -> httpx.Response:
        headers = {
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
            "Host": "mtg.test",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
        body = {"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}
        return await self.http.post("/mcp", headers=headers, content=json.dumps(body))

    async def aclose(self) -> None:
        await self.http.aclose()


def sse_json(resp: httpx.Response) -> dict:
    if resp.headers.get("content-type", "").startswith("application/json"):
        return resp.json()
    for line in resp.text.splitlines():
        if line.startswith("data:"):
            return json.loads(line[5:].strip())
    raise AssertionError(f"no SSE data in response: {resp.status_code} {resp.text[:200]}")


@pytest.fixture
def idp() -> FakeIdP:
    return FakeIdP()


TODAY = "2026-10-11"


@pytest.fixture(autouse=True)
def _fixed_today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scan_scryfall, "today", lambda: TODAY)


@pytest.fixture(autouse=True)
def _reset_theme_globals(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(theme, "PUBLIC_URL", theme.PUBLIC_URL)
    monkeypatch.setattr(theme, "WATCHLISTS", theme.WATCHLISTS)


@pytest.fixture(autouse=True, scope="module")
def _cards_a_file_adds_stay_in_it():
    held = dict(CARD_DB)
    yield
    CARD_DB.clear()
    CARD_DB.update(held)


@pytest.fixture(autouse=True)
def _empty_speed_log() -> None:
    from mtg_gateway import timing

    timing.speed_log._rows.clear()


@pytest.fixture(autouse=True)
def _forget_package_lists() -> None:
    from mtg_gateway import packages

    packages._MINE.clear()


OUTBOUND: list[str] = []
E2E = bool(os.environ.get("E2E_PUBLIC_URL"))
ONLINE = bool(os.environ.get("SCAN_LIVE")) or E2E


def _this_machine(host: str | bytes | None) -> bool:
    if ONLINE:
        return True
    host = (host.decode() if isinstance(host, bytes) else host or "").strip("[]")
    if host in ("", "localhost", "testserver"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _reserved(host: str | None) -> bool:
    name = (host or "").rstrip(".").lower()
    return name.endswith(".test") or name.endswith(".example")


def _refuse(where: str, host: str | None = None) -> None:
    if not _reserved(host):
        OUTBOUND.append(where)
    raise httpx.ConnectError(f"tests stay offline, refused: {where}")


_real_async_send = httpx.AsyncHTTPTransport.handle_async_request
_real_send = httpx.HTTPTransport.handle_request
_real_connect = socket.socket.connect
_real_getaddrinfo = socket.getaddrinfo


async def _offline_async_send(self: httpx.AsyncHTTPTransport, request: httpx.Request) -> httpx.Response:
    if not _this_machine(request.url.host):
        _refuse(str(request.url), request.url.host)
    return await _real_async_send(self, request)


def _offline_send(self: httpx.HTTPTransport, request: httpx.Request) -> httpx.Response:
    if not _this_machine(request.url.host):
        _refuse(str(request.url), request.url.host)
    return _real_send(self, request)


def _offline_connect(self: socket.socket, address: object) -> None:
    if self.family in (socket.AF_INET, socket.AF_INET6) and not _this_machine(address[0]):
        OUTBOUND.append(f"{address}")
        raise OSError(f"tests stay offline, refused: {address}")
    return _real_connect(self, address)


def _offline_getaddrinfo(host: str | bytes | None, *args: object, **kwargs: object) -> list:
    name = host.decode() if isinstance(host, bytes) else str(host)
    if not _this_machine(host) and name != socket.gethostname():
        if not _reserved(name):
            OUTBOUND.append(f"name lookup: {name}")
        raise socket.gaierror(socket.EAI_NONAME, f"tests stay offline, refused: {name}")
    return _real_getaddrinfo(host, *args, **kwargs)


httpx.AsyncHTTPTransport.handle_async_request = _offline_async_send
httpx.HTTPTransport.handle_request = _offline_send
socket.socket.connect = _offline_connect
socket.getaddrinfo = _offline_getaddrinfo

try:
    from playwright.sync_api import BrowserType
except ImportError:
    BrowserType = None

if BrowserType is not None and not ONLINE:
    _real_launch = BrowserType.launch

    def _offline_launch(self, **kwargs):
        if self.name == "chromium":
            rules = "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1"
            kwargs["args"] = [*(kwargs.get("args") or []), "--no-proxy-server", rules]
            kwargs.setdefault("proxy", {"server": "http://127.0.0.1:9", "bypass": "localhost,127.0.0.1"})
        return _real_launch(self, **kwargs)

    BrowserType.launch = _offline_launch


DECK_CHECK_REFUSED = """(() => {
  const real = window.fetch;
  if (!real) return;
  window.fetch = function (input, init) {
    let path = "";
    try { path = new URL(typeof input === "string" ? input : input.url, location.href).pathname; }
    catch (e) {}
    if (/^\\/decks\\/[^/]+\\/check$/.test(path)) {
      return Promise.reject(new TypeError("the tests refuse the deck check long-poll"));
    }
    return real.apply(this, arguments);
  };
})();"""
DECK_CHECK_LIVE = [False]


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "deck_check_live: the deck page's /decks/{id}/check long-poll is not refused in its browser",
    )


def pytest_collection_modifyitems(session: pytest.Session, config: pytest.Config, items: list) -> None:
    times = parts_of_the_suite.load()
    by_id = {it.nodeid: it for it in items}
    ids = list(by_id)
    assert len(ids) == len(items), "two tests share one id"
    parts = os.environ.get("MTG_TEST_PARTS")
    if parts:
        part = int(os.environ.get("MTG_TEST_PART", ""))
        if not 0 <= part < int(parts):
            raise pytest.UsageError(f"MTG_TEST_PART {part} is not a part of {parts}")
        kept = parts_of_the_suite.split(ids, int(parts), times)[part]
        whole = parts_of_the_suite.digest(ids)
        note = f"part {part} of {parts}: {len(kept)} of {len(ids)} tests, list {whole}"
        if hasattr(config, "workeroutput"):
            config.workeroutput["part_note"] = note
        else:
            _PART_NOTES.add(note)
        held = set(kept)
        left = [it for it in items if it.nodeid not in held]
        if left:
            config.hook.pytest_deselected(items=left)
        ids = kept
    workers = int(os.environ.get("PYTEST_XDIST_WORKER_COUNT", "1"))
    items[:] = [by_id[i] for i in parts_of_the_suite.slowest_first(ids, times, workers)]


_PART_NOTES: set[str] = set()


def pytest_collection_finish() -> None:
    gc.collect()
    gc.freeze()


@pytest.hookimpl(optionalhook=True)
def pytest_testnodedown(node: Any, error: object) -> None:
    note = getattr(node, "workeroutput", {}).get("part_note")
    if note:
        _PART_NOTES.add(note)
    reached = getattr(node, "workeroutput", {}).get("reached")
    if reached:
        _REACHED.append(reach.unpack(reached))


def pytest_terminal_summary(terminalreporter: Any) -> None:
    for note in sorted(_PART_NOTES):
        terminalreporter.write_line(note)
    if _REACHED:
        for line in reach.lines(*reach.pack_with_key(_REACHED)):
            terminalreporter.write_line(line)


_REACHED: list[dict[str, dict[str, list[str]]]] = []


def pytest_collectstart(collector: pytest.Collector) -> None:
    if reach.RECORDER and isinstance(collector, pytest.Module):
        reach.RECORDER.collecting(collector.nodeid)


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_protocol(item: pytest.Item) -> None:
    if reach.RECORDER:
        reach.RECORDER.begin(item.nodeid.split("::")[0])


@pytest.fixture(autouse=True)
def _deck_check_default(request: pytest.FixtureRequest):
    DECK_CHECK_LIVE[0] = request.node.get_closest_marker("deck_check_live") is not None
    yield
    DECK_CHECK_LIVE[0] = False


try:
    from playwright.sync_api import Browser as _Browser
except ImportError:
    _Browser = None

if _Browser is not None and not E2E:
    _real_new_context = _Browser.new_context
    _real_new_page = _Browser.new_page

    def _context_refusing_check(self, *args, **kwargs):
        ctx = _real_new_context(self, *args, **kwargs)
        if not DECK_CHECK_LIVE[0]:
            ctx.add_init_script(DECK_CHECK_REFUSED)
        return ctx

    def _page_refusing_check(self, *args, **kwargs):
        page = _real_new_page(self, *args, **kwargs)
        if not DECK_CHECK_LIVE[0]:
            page.context.add_init_script(DECK_CHECK_REFUSED)
        return page

    _Browser.new_context = _context_refusing_check
    _Browser.new_page = _page_refusing_check


@pytest.fixture(autouse=True)
def _offline(monkeypatch: pytest.MonkeyPatch):
    if E2E:
        yield
        return
    real = scan_pkg.ScryfallClient

    def recorded(*args, **kwargs):
        if kwargs.get("http") is None:
            kwargs.update(base="https://scryfall.test", http=FakeScryfall().client())
            args = args[1:]
        return real(*args, **kwargs)

    early = _unreported()
    assert early == [], f"something reached the network after an earlier test ended: {early}"
    monkeypatch.setattr(scan_pkg, "ScryfallClient", recorded)
    yield
    reached = _unreported()
    assert reached == [], f"a test reached the network: {reached}"


_REPORTED = [0]


def _unreported() -> list[str]:
    new = OUTBOUND[_REPORTED[0] :]
    _REPORTED[0] = len(OUTBOUND)
    return new


@pytest.fixture(autouse=True, scope="session")
def _offline_to_the_end():
    yield
    late = _unreported()
    assert late == [], f"something reached the network after the last test ended: {late}"


@contextlib.asynccontextmanager
async def running(h: Harness):
    started = asyncio.Event()
    stop = asyncio.Event()

    async def runner() -> None:
        async with h.app.router.lifespan_context(h.app):
            started.set()
            await stop.wait()

    task = asyncio.create_task(runner())
    await started.wait()
    try:
        yield h
    finally:
        stop.set()
        await task
        await h.aclose()


@pytest.fixture
async def gw(tmp_path: Path, idp: FakeIdP):
    async with running(Harness(make_settings(tmp_path), idp)) as h:
        yield h


class Stack:
    def __init__(
        self,
        h: Harness,
        ark: FakeArchidekt | None = None,
        sf: FakeScryfall | None = None,
        options: StackOptions | None = None,
    ):
        self.h = h
        self.ark = ark
        self.sf = sf
        self.options = options or AUTO

    @property
    def gw(self) -> Any:
        return self.h.app.state.gateway


@dataclasses.dataclass(frozen=True)
class StackOptions:
    settings: Mapping[str, object] = dataclasses.field(
        default_factory=lambda: {"writes_enabled": True, "approval_mode_default": "auto"}
    )
    archidekt: Callable[[], FakeArchidekt] | None = FakeArchidekt
    mystic_forge: Callable[[], MCPServer | Server[Any]] | None = None
    scryfall: bool = False
    started: Callable[[Stack], None] | None = None

    def but(self, **changes: Any) -> StackOptions:
        return dataclasses.replace(self, **changes)


ARK_BASE = "https://ark.test/api"
AUTO = StackOptions()
AUTO_PROXY = AUTO.but(mystic_forge=fake_mystic_forge)
COLLECTION = StackOptions(settings={"writes_enabled": True}, mystic_forge=fake_mystic_forge, scryfall=True)


def build_stack(tmp_path: Path, idp: FakeIdP, options: StackOptions = AUTO) -> Stack:
    ark = options.archidekt() if options.archidekt else None
    over = {"archidekt_base": ARK_BASE} if ark is not None else {}
    settings = make_settings(tmp_path, **over, **options.settings)
    kw: dict[str, object] = {}
    if ark is not None:
        client = ArchidektClient(settings.archidekt_base, "test-agent", Pacer(0.0), http=ark.client())
        kw["archidekt"] = client
    if options.mystic_forge is not None:
        server = options.mystic_forge
        kw["mf_proxy"] = MysticForgeProxy("http://mf.test/mcp", client_factory=lambda: Client(server()))
    return Stack(Harness(settings, idp, **kw), ark, options=options)


@contextlib.asynccontextmanager
async def run_stack(st: Stack):
    async with running(st.h):
        if st.options.scryfall:
            st.sf = FakeScryfall()
            st.gw.scan.scryfall = scan_scryfall.ScryfallClient(
                "https://scryfall.test", min_interval=0.0, http=st.sf.client()
            )
        if st.options.started is not None:
            st.options.started(st)
        yield st


@contextlib.asynccontextmanager
async def open_stack(tmp_path: Path, idp: FakeIdP, options: StackOptions = AUTO):
    async with run_stack(build_stack(tmp_path, idp, options)) as st:
        yield st


def stack_with(options: StackOptions):

    @pytest.fixture
    def stack_options() -> StackOptions:
        return options

    return stack_options


@pytest.fixture
def stack_options() -> StackOptions:
    return AUTO


@pytest.fixture
async def stack(tmp_path: Path, idp: FakeIdP, stack_options: StackOptions):
    async with open_stack(tmp_path, idp, stack_options) as st:
        yield st


EXPECTED_SKIPS = (
    "set SCAN_LIVE=1 to query api.scryfall.com",
    "screenshots only on request",
    "the guard stands aside when going online",
    "the text size is the same in both themes",
    "no change",
    "the click sweep runs on a change's pages (MTG_CHECK_PAGES) or before a release (MTG_FULL_SWEEP=1)",
)
_SKIPPED: list[tuple[str, str]] = []


def _skip_reason(report: Any) -> str:
    longrepr = report.longrepr
    reason = longrepr[2] if isinstance(longrepr, tuple) and len(longrepr) == 3 else str(longrepr)
    return reason.removeprefix("Skipped: ")


def _note_skip(report: Any) -> None:
    if report.skipped and not hasattr(report, "wasxfail"):
        _SKIPPED.append((report.nodeid, _skip_reason(report)))


def unexpected_skips(skipped: list[tuple[str, str]]) -> list[tuple[str, str]]:
    return [(node, why) for node, why in skipped if why not in EXPECTED_SKIPS]


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    _note_skip(report)


def pytest_collectreport(report: pytest.CollectReport) -> None:
    _note_skip(report)


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    if reach.RECORDER:
        if hasattr(session.config, "workeroutput"):
            session.config.workeroutput["reached"] = reach.pack(reach.RECORDER.data())
        elif not session.config.getoption("numprocesses", None):
            _REACHED.append(reach.RECORDER.data())
    if os.environ.get("MTG_ONLY_EXPECTED_SKIPS") != "1" or hasattr(session.config, "workerinput"):
        return
    bad = unexpected_skips(_SKIPPED)
    if not bad:
        return
    tr = session.config.pluginmanager.get_plugin("terminalreporter")
    lines = [f"{len(bad)} test(s) skipped for a reason CI does not allow (tests/conftest.py EXPECTED_SKIPS):"]
    lines += [f"  {node}: {why}" for node, why in bad]
    if tr is not None:
        tr.write_line("\n".join(lines), red=True)
    session.exitstatus = pytest.ExitCode.TESTS_FAILED


def guard_ready_for_tap(page) -> None:
    guard_page_focused(page)
    page.evaluate("() => window.dispatchEvent(new Event('blur'))")


def guard_page_focused(page) -> None:
    page.bring_to_front()
    page.wait_for_function("() => document.hasFocus() && document.visibilityState === 'visible'")
