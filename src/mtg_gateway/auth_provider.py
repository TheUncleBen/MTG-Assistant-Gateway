from __future__ import annotations

import base64
import binascii
import contextvars
import dataclasses
import hashlib
import hmac
import ipaddress
import logging
import secrets
import sqlite3
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import unquote, urlparse

from mcp.server.auth.middleware.client_auth import AuthenticationError, ClientAuthenticator
from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    OAuthAuthorizationServerProvider,
    RefreshToken,
    RegistrationError,
    TokenError,
    construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from starlette.requests import Request

from . import assistants, dbwait, masked, smallpage
from .busy import outage
from .cimd import (
    CimdBusy,
    CimdError,
    CimdFetcher,
    CimdHeldBack,
    CimdThrottled,
    CimdUnavailable,
    check_redirect_uri,
    is_cimd_client_id,
    sanitise_client_name,
    validate_document,
)
from .config import Settings
from .db import Database, hash_token
from .membership import SIGN_IN_AGAIN, Membership, MembershipChecker, assistant_holder, login_holder
from .oidc import Identity, IdPTokens, OIDCClient, OIDCError, pkce_pair

logger = logging.getLogger(__name__)

BROWSER_COOKIE = "mtg_login"
BROWSER_KEY: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar(
    "mtg_browser_key", default=None
)
CONSENT_PATH = "/authorize/confirm"
CIMD_STALE_FOR = 7 * 86400
SECRET_HASH_KEY = "client_secret_hash"


def _origin(url: str) -> str:
    p = urlparse(url)
    port = f":{p.port}" if p.port else ""
    host = f"[{p.hostname}]" if p.hostname and ":" in p.hostname else (p.hostname or "")
    return f"{p.scheme}://{host}{port}"


DISABLED_MESSAGE = "Your account has been disabled on this gateway."


def cookie_name(base: str, settings: Settings) -> str:
    return f"__Host-{base}" if settings.public_url.startswith("https://") else base


def _eq(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


EXCHANGE_HINTS = {
    "client": (
        "the identity provider refused the gateway's client ID or client secret. Check that "
        "MTG_OIDC_CLIENT_ID and the client secret (MTG_OIDC_CLIENT_SECRET_FILE) match the provider, "
        "and that the provider's client type is Confidential."
    ),
    "grant": (
        "the identity provider refused the sign-in code. It may have expired or been used already; "
        "if it keeps happening, check the provider's redirect URI."
    ),
    "id_token": (
        "the gateway could not validate the identity provider's ID token. Check that the provider "
        "has a Signing Key and no Encryption Key, that the client ID matches, and that both servers' "
        "clocks are right."
    ),
    "unreachable": (
        "the gateway got no usable answer from the identity provider. If it keeps happening, check "
        "that the gateway can reach the provider."
    ),
    "other": "the code exchange with the identity provider failed.",
}


class LoginError(Exception):
    def __init__(self, message: str, status: int = 400, kind: str = "failed"):
        super().__init__(message)
        self.status = status
        self.kind = kind


MAX_STATE_LEN = 512

LOGIN_STARTS_PER_MINUTE = 30
RETRY_GRACE_SECONDS = 30
TOKEN_WAIT_SECONDS = 10.0
TOKEN_BUSY = (
    "the gateway is busy (its database is being backed up or changed); nothing was changed, try again"
)


@dataclasses.dataclass
class _Rotation:
    at: float
    client_id: str
    family: str
    refresh_hash: str
    access_hash: str
    created_at: int
    used: bool = False


SHARED_SOURCE_WARN_BROWSERS = 50
TOO_MANY_LOGINS = "Too many sign-in attempts from your network. Try again later."


class LoginThrottled(Exception): ...


def login_source(ip: str | None) -> str | None:
    try:
        addr = ipaddress.ip_address(ip or "")
    except ValueError:
        return None
    if isinstance(addr, ipaddress.IPv6Address):
        if addr.ipv4_mapped is not None:
            return str(addr.ipv4_mapped)
        return str(ipaddress.ip_network(f"{addr}/64", strict=False))
    return str(addr)


class LoginStartLimiter:
    MAX_TRACKED = 10_000

    def __init__(self, per_minute: int = LOGIN_STARTS_PER_MINUTE):
        self.per_minute = per_minute
        self._buckets: dict[str, tuple[float, float]] = {}

    def allow(self, source: str, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        rate = self.per_minute / 60.0
        tokens, at = self._buckets.get(source, (float(self.per_minute), now))
        tokens = min(float(self.per_minute), tokens + (now - at) * rate)
        if tokens < 1:
            self._buckets[source] = (tokens, now)
            return False
        self._buckets[source] = (tokens - 1, now)
        if len(self._buckets) > self.MAX_TRACKED:
            full = 60.0
            self._buckets = {k: v for k, v in self._buckets.items() if now - v[1] < full}
            if len(self._buckets) > self.MAX_TRACKED:
                self._buckets.clear()
        return True


class GatewayAuthProvider(OAuthAuthorizationServerProvider[AuthorizationCode, RefreshToken, AccessToken]):
    def __init__(
        self,
        settings: Settings,
        db: Database,
        oidc: OIDCClient,
        *,
        cimd: CimdFetcher | None = None,
        membership: MembershipChecker | None = None,
    ):
        self.settings = settings
        self.db = db
        self.oidc = oidc
        self.membership = membership if membership is not None else MembershipChecker(settings, db, oidc)
        self.cimd = cimd if cimd is not None else CimdFetcher(allowed_hosts=settings.cimd_allowed_hosts)
        self.login_limiter = LoginStartLimiter()
        self.ttl_source: Callable[[str], int] | None = None
        self._rotations: dict[str, _Rotation] = {}
        self._rotated_access: dict[str, str] = {}
        self._retries: set[str] = set()
        self._source_browsers: dict[str, set[str]] = {}
        self._warned_sources: set[str] = set()
        self._trusted_nets: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
        for entry in settings.trusted_proxies:
            try:
                self._trusted_nets.append(ipaddress.ip_network(entry, strict=False))
            except ValueError:
                pass

    def _ttl(self, key: str) -> int:
        if self.ttl_source is not None:
            return int(self.ttl_source(key))
        return int(getattr(self.settings, key))

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        info = self.db.get_client(client_id)
        if info:
            info = {k: v for k, v in info.items() if k not in (SECRET_HASH_KEY, "client_secret")}
            return OAuthClientInformationFull.model_validate(info)
        if self.settings.cimd_enabled and is_cimd_client_id(client_id):
            for _ in range(2):
                info = await self._cimd_client(client_id)
                if not info:
                    return None
                try:
                    validate_document(client_id, info)
                    return OAuthClientInformationFull.model_validate(info)
                except (CimdError, ValueError):
                    logger.info("discarding a stored metadata document that no longer validates")
                    self.db.expire_cimd_client(client_id)
        return None

    async def _cimd_client(self, url: str) -> dict[str, Any] | None:
        cached = self.db.get_cimd_client(url)
        if cached:
            return cached
        known = self.db.cimd_client_known(url)
        try:
            info, ttl = await self.cimd.fetch(url, known=known)
        except (CimdBusy, CimdUnavailable) as exc:
            if known:
                stale = self.db.get_cimd_client(url, stale_for=CIMD_STALE_FOR)
                if stale:
                    logger.warning("using the last good metadata document of %s: %s", url[:120], exc)
                    return stale
            if isinstance(exc, CimdBusy | CimdHeldBack):
                return None
            self._cimd_rejected(url, exc)
            return None
        except CimdThrottled:
            return None
        except CimdError as exc:
            self.db.expire_cimd_client(url)
            self._cimd_rejected(url, exc)
            return None
        self.db.save_cimd_client(url, info, ttl)
        self.db.audit("cimd_accepted", client_id=url[:200], detail={"client_name": info["client_name"]})
        return info

    def _cimd_rejected(self, url: str, exc: Exception) -> None:
        logger.info("rejected client id metadata document %s: %s", url[:120], exc)
        self.db.audit("cimd_rejected", client_id=url[:200], detail={"reason": str(exc)[:200]})

    @staticmethod
    def is_cimd_client(client: OAuthClientInformationFull) -> bool:
        return is_cimd_client_id(client.client_id)

    def client_secret_hash(self, client_id: str) -> str | None:
        info = self.db.get_client(client_id)
        if not info:
            return None
        if info.get("client_secret"):
            return hash_token(info["client_secret"])
        return info.get(SECRET_HASH_KEY)

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        max_uris, max_uri_len, max_bytes = 10, 2000, 8 * 1024
        uris = client_info.redirect_uris or []
        if len(uris) > max_uris:
            raise RegistrationError("invalid_redirect_uri", f"at most {max_uris} redirect URIs")
        for uri in uris:
            if len(str(uri)) > max_uri_len:
                raise RegistrationError(
                    "invalid_redirect_uri", f"redirect URI longer than {max_uri_len} characters"
                )
            problem = check_redirect_uri(str(uri))
            if problem:
                raise RegistrationError("invalid_redirect_uri", problem)
        for field in (
            "client_uri",
            "logo_uri",
            "contacts",
            "tos_uri",
            "policy_uri",
            "jwks_uri",
            "jwks",
            "software_id",
            "software_version",
        ):
            setattr(client_info, field, None)
        if len(client_info.model_dump_json(exclude_none=True)) > max_bytes:
            raise RegistrationError("invalid_client_metadata", "client metadata is too large")
        info = client_info.model_dump(mode="json", exclude_none=True)
        if isinstance(info.get("client_name"), str):
            info["client_name"] = sanitise_client_name(info["client_name"])
        secret = info.pop("client_secret", None)
        if secret:
            info[SECRET_HASH_KEY] = hash_token(secret)
        self.db.save_client(client_info.client_id, info)
        hosts: list[str] = []
        for uri in uris:
            host = (urlparse(str(uri)).hostname or "")[:100]
            if host and host not in hosts and len(hosts) < 3:
                hosts.append(host)
        self.db.audit(
            "client_registered",
            client_id=client_info.client_id,
            detail={
                "client_name": info.get("client_name"),
                "redirect_uri_count": len(uris),
                "redirect_hosts": hosts,
            },
        )

    @staticmethod
    def binding_hash(browser_key: str) -> str:
        return hash_token(f"login-binding:{browser_key}")

    def _new_login_binding(self) -> str | None:
        holder = BROWSER_KEY.get()
        if holder is None:
            return None
        holder["used"] = True
        return self.binding_hash(holder["key"])

    def _admit_login(self) -> str | None:
        holder = BROWSER_KEY.get()
        ip = holder.get("client_ip") if holder else None
        source = login_source(ip)
        if source is None:
            return None
        addr = ipaddress.ip_address(ip or "")
        if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
            addr = addr.ipv4_mapped
        trusted = any(addr in net for net in self._trusted_nets)
        if holder is not None and not trusted:
            self._note_shared_source(str(addr), str(holder.get("key", "")))
        if addr.is_global and not trusted and not self.login_limiter.allow(source):
            raise LoginThrottled(source)
        return hash_token(f"login-source:{source}")

    def _note_shared_source(self, ip: str, browser_key: str) -> None:
        if ip in self._warned_sources:
            return
        seen = self._source_browsers.setdefault(ip, set())
        seen.add(hash_token(browser_key)[:16])
        if len(seen) >= SHARED_SOURCE_WARN_BROWSERS:
            logger.warning(
                "%d different browsers started sign-ins from %s. If that is your reverse proxy, add "
                "its address to MTG_TRUSTED_PROXIES so the gateway sees each visitor's own address.",
                len(seen),
                ip,
            )
            self._warned_sources.add(ip)
            del self._source_browsers[ip]
            if len(self._warned_sources) > 1000:
                self._warned_sources.clear()
        elif len(self._source_browsers) > 1000:
            self._source_browsers.clear()

    def same_browser(self, session: dict[str, Any], browser_key: str | None) -> bool:
        expected = session.get("binding_hash")
        if not expected or not browser_key:
            return False
        return _eq(self.binding_hash(browser_key), expected)

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        if params.state is not None and len(params.state) > MAX_STATE_LEN:
            raise AuthorizeError("invalid_request", f"state longer than {MAX_STATE_LEN} characters")
        if not 43 <= len(params.code_challenge or "") <= 128:
            raise AuthorizeError("invalid_request", "code_challenge must be 43-128 characters (RFC 7636)")
        if params.resource and params.resource.rstrip("/") != self.settings.mcp_url:
            raise AuthorizeError(
                "invalid_target", "unknown resource; this server only issues tokens for its own MCP endpoint"
            )
        if params.resource:
            params.resource = self.settings.mcp_url
        if not params.scopes:
            params.scopes = (client.scope or "mtg").split()
        try:
            source_hash = self._admit_login()
        except LoginThrottled as exc:
            raise AuthorizeError("temporarily_unavailable", TOO_MANY_LOGINS) from exc
        login_id = secrets.token_urlsafe(32)
        nonce = secrets.token_urlsafe(24)
        verifier, _challenge = pkce_pair()
        self.db.create_login_session(
            login_id,
            client_id=client.client_id,
            params=params.model_dump(mode="json"),
            oidc_nonce=nonce,
            oidc_code_verifier=verifier,
            ttl=self.settings.login_ttl,
            binding_hash=self._new_login_binding(),
            source_hash=source_hash,
        )
        return f"{self.settings.public_url}{CONSENT_PATH}?state={login_id}"

    async def _idp_url(self, login_id: str, nonce: str, challenge: str) -> str:
        try:
            return await self.oidc.authorization_url(state=login_id, nonce=nonce, code_challenge=challenge)
        except OIDCError as exc:
            logger.error("identity provider unreachable during authorize: %s", exc)
            raise AuthorizeError("temporarily_unavailable", "identity provider unavailable") from exc

    def _consent_key(self, login_id: str, browser_key: str | None) -> bytes:
        return hmac.new(
            self.settings.session_secret.encode(),
            f"consent:{login_id}:{self.binding_hash(browser_key or '')}".encode(),
            hashlib.sha256,
        ).digest()

    def consent_csrf(self, login_id: str, browser_key: str | None) -> str:
        return masked.mask(self._consent_key(login_id, browser_key))

    def check_consent_csrf(self, login_id: str, token: str | None, browser_key: str | None) -> bool:
        return bool(login_id and token and browser_key) and masked.matches(
            self._consent_key(login_id, browser_key), token or ""
        )

    async def _consent_session(
        self, login_id: str, browser_key: str | None, *, pop: bool = False
    ) -> dict[str, Any] | None:
        session = self.db.get_login_session(login_id)
        if session is None or not self.same_browser(session, browser_key):
            return None
        if await self.get_client(session["client_id"]) is None:
            return None
        if pop:
            return self.db.pop_login_session(login_id)
        return session

    async def deny_login(self, login_id: str, browser_key: str | None) -> str:
        session = await self._consent_session(login_id, browser_key, pop=True)
        if session is None:
            raise LoginError(smallpage.EXPIRED_APP, kind="expired")
        params = AuthorizationParams.model_validate(session["params"])
        self.db.audit(
            "login_denied", client_id=session["client_id"][:200], detail={"by": "user", "where": "consent"}
        )
        return construct_redirect_uri(
            str(params.redirect_uri),
            error="access_denied",
            error_description="the user declined on the gateway's confirmation page",
            state=params.state,
        )

    async def idp_origin(self) -> str:
        try:
            return _origin(str((await self.oidc.metadata())["authorization_endpoint"]))
        except OIDCError:
            return _origin(self.settings.oidc_issuer)

    async def consent_details(self, login_id: str, browser_key: str | None) -> dict[str, Any] | None:
        session = await self._consent_session(login_id, browser_key)
        if session is None:
            return None
        client = await self.get_client(session["client_id"])
        if client is None:
            return None
        redirect = str(AuthorizationParams.model_validate(session["params"]).redirect_uri)
        host = urlparse(redirect).hostname or ""
        idp_origin = await self.idp_origin()
        return {
            "client_name": sanitise_client_name(client.client_name or "").strip() or "an application",
            "client_host": urlparse(session["client_id"]).hostname or ""
            if self.is_cimd_client(client)
            else "",
            "redirect_host": host,
            "redirect_uri": redirect,
            "loopback": host in ("localhost", "127.0.0.1", "::1"),
            "form_action": tuple(dict.fromkeys((idp_origin, _origin(redirect)))),
        }

    async def continue_login(self, login_id: str, browser_key: str | None) -> str:
        session = await self._consent_session(login_id, browser_key)
        if session is None:
            raise LoginError(smallpage.EXPIRED_APP, kind="expired")
        verifier = session["oidc_code_verifier"]
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).decode().rstrip("=")
        )
        try:
            return await self._idp_url(login_id, session["oidc_nonce"], challenge)
        except AuthorizeError as exc:
            raise LoginError(smallpage.UNAVAILABLE, 503, kind="unavailable") from exc

    async def finish_idp_leg(
        self, *, state: str | None, code: str | None, error: str | None, cookie_value: str | None
    ) -> tuple[dict[str, Any], Identity | None]:
        if not state:
            logger.warning("sign-in callback without a state parameter")
            raise LoginError(smallpage.SIGNIN_FAILED)
        pending = self.db.get_login_session(state)
        if pending is None:
            raise LoginError(smallpage.EXPIRED_APP, kind="expired")
        if not self.same_browser(pending, cookie_value):
            logger.warning("sign-in callback from a different browser than the one that started it")
            raise LoginError(smallpage.EXPIRED_APP, 403, kind="expired")
        session = self.db.pop_login_session(state)
        if session is None:
            raise LoginError(smallpage.EXPIRED_APP, kind="expired")
        if error:
            self.db.audit("login_denied", client_id=session["client_id"], detail={"error": error})
            return session, None
        if not code:
            logger.warning("sign-in callback without a code parameter")
            raise LoginError(smallpage.SIGNIN_FAILED)
        try:
            identity = await self.oidc.exchange_code(
                code, session["oidc_code_verifier"], session["oidc_nonce"]
            )
        except OIDCError as exc:
            logger.warning(
                "identity provider exchange failed: %s. Sign-in refused: %s",
                exc,
                EXCHANGE_HINTS.get(exc.reason, EXCHANGE_HINTS["other"]),
            )
            raise LoginError(smallpage.SIGNIN_FAILED, 500) from exc

        known = self.db.get_user(identity.sub)
        pinned = (known or {}).get("idp_issuer")
        if pinned and pinned.rstrip("/") != self.oidc.issuer.rstrip("/"):
            if pinned.rstrip("/") in self.settings.oidc_previous_issuers:
                self.db.set_user_issuer(identity.sub, self.oidc.issuer)
                self.db.audit("issuer_repinned", sub=identity.sub, client_id=session["client_id"])
            else:
                self.db.audit("login_rejected_issuer", sub=identity.sub, client_id=session["client_id"])
                raise LoginError(
                    "This account belongs to a different sign-in provider than the one this gateway "
                    "uses now. Ask the gateway's admin to delete the old account's data, then sign in "
                    "again.",
                    403,
                    kind="refused",
                )

        if not self.settings.grants_access(identity.groups):
            self.db.audit("login_rejected_group", sub=identity.sub, client_id=session["client_id"])
            self.db.drop_member(identity.sub, identity.groups)
            raise LoginError(
                "Your account is not in the group that may use this service.", 403, kind="refused"
            )

        if known and known.get("disabled_at"):
            self.db.audit("login_rejected_disabled", sub=identity.sub, client_id=session["client_id"])
            self.db.delete_browser_sessions_for(identity.sub, "disabled")
            raise LoginError(DISABLED_MESSAGE, 403, kind="refused")

        self._record_user(identity)
        session["grant_holder"] = login_holder(state)
        self.membership.store(
            session["grant_holder"],
            identity.sub,
            IdPTokens(
                access_token=identity.idp_access_token,
                access_expires_at=identity.idp_access_expires_at,
                refresh_token=identity.idp_refresh_token,
            ),
        )
        await self.membership.avatars.update(
            identity.sub, identity.raw_claims, self.membership.picture_fetcher(identity.idp_access_token)
        )
        return session, identity

    async def complete_login(
        self, *, state: str | None, code: str | None, error: str | None, cookie_value: str | None
    ) -> str:
        session, identity = await self.finish_idp_leg(
            state=state, code=code, error=error, cookie_value=cookie_value
        )
        params = AuthorizationParams.model_validate(session["params"])
        client_redirect = str(params.redirect_uri)
        if identity is None:
            return construct_redirect_uri(
                client_redirect,
                error="access_denied",
                error_description="sign-in was canceled or denied",
                state=params.state,
            )
        self.membership.adopt(session["grant_holder"], assistant_holder(identity.sub))
        gw_code = secrets.token_urlsafe(32)
        expires_at = int(time.time()) + self.settings.auth_code_ttl
        auth_code = AuthorizationCode(
            code=gw_code,
            scopes=params.scopes or [],
            expires_at=expires_at,
            client_id=session["client_id"],
            code_challenge=params.code_challenge,
            redirect_uri=params.redirect_uri,
            redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
            resource=params.resource or self.settings.mcp_url,
            subject=identity.sub,
        )
        self.db.save_auth_code(
            gw_code,
            client_id=session["client_id"],
            data=auth_code.model_dump(mode="json", exclude={"code"}),
            expires_at=expires_at,
        )
        self.db.audit("login_ok", sub=identity.sub, client_id=session["client_id"])
        if is_cimd_client_id(session["client_id"]):
            self.db.mark_cimd_client_signed_in(session["client_id"])
        return construct_redirect_uri(client_redirect, code=gw_code, state=params.state)

    async def start_idp_login(
        self, client_id: str, params: dict[str, Any], *, force_login: bool = False, max_age: int | None = None
    ) -> str:
        try:
            source_hash = self._admit_login()
        except LoginThrottled as exc:
            raise LoginError(TOO_MANY_LOGINS, 429, kind="refused") from exc
        login_id = secrets.token_urlsafe(32)
        nonce = secrets.token_urlsafe(24)
        verifier, challenge = pkce_pair()
        self.db.create_login_session(
            login_id,
            client_id=client_id,
            params=params,
            oidc_nonce=nonce,
            oidc_code_verifier=verifier,
            ttl=self.settings.login_ttl,
            binding_hash=self._new_login_binding(),
            source_hash=source_hash,
        )
        try:
            return await self.oidc.authorization_url(
                state=login_id,
                nonce=nonce,
                code_challenge=challenge,
                prompt="login" if force_login else None,
                max_age=max_age,
            )
        except OIDCError as exc:
            raise LoginError(smallpage.UNAVAILABLE, 502, kind="unavailable") from exc

    async def _require_member(self, sub: str) -> None:
        user = self.db.get_user(sub)
        if user is None:
            raise TokenError("invalid_grant", "sign in again to keep using this service")
        if user.get("disabled_at"):
            raise TokenError("invalid_grant", "this account has been disabled on this gateway")
        outcome = await self.membership.check(sub)
        if outcome is Membership.UNAVAILABLE:
            raise TokenError("invalid_request", outage("unavailable", "The identity provider", again=True))
        if outcome is Membership.SIGN_IN:
            raise TokenError("invalid_request", SIGN_IN_AGAIN.format(url=self.settings.public_url))
        if outcome is Membership.REVOKED:
            raise TokenError("invalid_grant", "sign in again to keep using this service")

    def _recheck_membership(self, sub: str, client_id: str, family: str, auth_time: int) -> None:
        user = self.db.get_user(sub)
        reason = None
        if user is None:
            reason = "unknown_user"
        elif user.get("disabled_at"):
            reason = "disabled"
        elif not self.settings.grants_access(user["groups"]):
            reason = "group"
        elif auth_time + self._ttl("refresh_token_ttl") < int(time.time()):
            reason = "reauth_due"
        if reason is None:
            self.db.touch_user(sub)
            return
        self.db.revoke_family(family)
        self.db.audit("refresh_rejected", sub=sub, client_id=client_id, detail={"reason": reason})
        if reason == "disabled":
            raise TokenError("invalid_grant", "this account has been disabled on this gateway")
        raise TokenError("invalid_grant", "sign in again to keep using this service")

    def _record_user(self, identity: Identity) -> None:
        self.db.upsert_user(
            identity.sub,
            email=identity.email,
            name=identity.name,
            preferred_username=identity.preferred_username,
            groups=identity.groups,
            issuer=self.oidc.issuer,
        )

    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> AuthorizationCode | None:
        data = self.db.get_auth_code(authorization_code, client.client_id)
        if data is None:
            return None
        if "used_family" in data:
            self.db.revoke_family(data["used_family"])
            self.db.audit("code_reuse_detected", client_id=client.client_id)
            return None
        return AuthorizationCode.model_validate({**data, "code": authorization_code})

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        family = secrets.token_urlsafe(16)
        if not authorization_code.subject:
            raise TokenError("invalid_grant", "authorization code has no subject")
        await self._require_member(authorization_code.subject)
        subject = authorization_code.subject

        def exchange() -> OAuthToken:
            if self.db.get_user(subject) is None:
                raise TokenError("invalid_grant", "sign in again to keep using this service")
            if not self.db.use_auth_code(authorization_code.code, family):
                raise TokenError("invalid_grant", "authorization code already used")
            return self._issue(
                client.client_id,
                subject,
                authorization_code.scopes,
                authorization_code.resource,
                family,
                auth_time=int(time.time()),
            )

        return await self._all_or_nothing(exchange)

    async def _all_or_nothing(self, work: Callable[[], OAuthToken]) -> OAuthToken:
        if not self.db.write_free():
            await dbwait.until_write_free(self.db, TOKEN_WAIT_SECONDS)
        refused: TokenError | None = None
        try:
            with self.db.atomic():
                try:
                    return work()
                except TokenError as exc:
                    refused = exc
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc):
                raise
            logger.warning("a token request was turned away: the database stayed locked")
            raise TokenError("invalid_request", TOKEN_BUSY) from exc
        assert refused is not None
        raise refused

    async def load_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: str
    ) -> RefreshToken | None:
        row = self.db.get_token(refresh_token, "refresh", include_revoked=True)
        if row is None or row["client_id"] != client.client_id:
            return None
        if row["revoked"] and self._retry_grace(hash_token(refresh_token), client.client_id) is not None:
            self._retries.add(hash_token(refresh_token))
        elif row["revoked"]:
            self.db.revoke_family(row["family"])
            self.db.audit("refresh_reuse_detected", sub=row["sub"], client_id=row["client_id"])
            return None
        return RefreshToken(
            token=refresh_token,
            client_id=row["client_id"],
            scopes=row["scopes"],
            expires_at=row["expires_at"],
            resource=row["resource"],
            subject=row["sub"],
        )

    async def exchange_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: RefreshToken, scopes: list[str]
    ) -> OAuthToken:
        if refresh_token.subject:
            await self._require_member(refresh_token.subject)
        old_hash = hash_token(refresh_token.token)
        return await self._all_or_nothing(lambda: self._rotate(client, refresh_token, scopes, old_hash))

    def _rotate(
        self,
        client: OAuthClientInformationFull,
        refresh_token: RefreshToken,
        scopes: list[str],
        old_hash: str,
    ) -> OAuthToken:
        row = self.db.get_token(refresh_token.token, "refresh")
        retry = None
        if row is None and old_hash in self._retries:
            self._retries.discard(old_hash)
            retry = self._retry_grace(old_hash, client.client_id)
            if retry is not None:
                row = self.db.get_token(refresh_token.token, "refresh", include_revoked=True)
        if row is None or (retry is None and row["revoked"]):
            raise TokenError("invalid_grant", "refresh token is not valid")
        if retry is not None:
            self.db.revoke_generation(row["family"], retry.created_at)
            self.db.audit("refresh_retry_answered", sub=row["sub"], client_id=client.client_id)
        else:
            self.db.revoke_generation(row["family"], row["created_at"])
        if not refresh_token.subject:
            raise TokenError("invalid_grant", "refresh token has no subject")
        user = self.db.get_user(refresh_token.subject or "")
        auth_time = int(row["auth_time"] or (user or {}).get("last_login_at") or row["created_at"])
        self._recheck_membership(refresh_token.subject, client.client_id, row["family"], auth_time)
        if is_cimd_client_id(client.client_id):
            self.db.mark_cimd_client_signed_in(client.client_id)
        issued = self._issue(
            client.client_id,
            refresh_token.subject,
            scopes,
            refresh_token.resource,
            row["family"],
            auth_time=auth_time,
            event="tokens_refreshed",
        )
        self._note_rotation(old_hash, client.client_id, row["family"], issued, at=retry.at if retry else None)
        return issued

    def _note_rotation(
        self, old_hash: str, client_id: str, family: str, issued: OAuthToken, *, at: float | None
    ) -> None:
        now = time.time()
        for key in [k for k, r in self._rotations.items() if now - r.at > RETRY_GRACE_SECONDS]:
            gone = self._rotations.pop(key)
            self._rotated_access.pop(gone.access_hash, None)
        was = self._rotations.get(old_hash)
        if was is not None:
            self._rotated_access.pop(was.access_hash, None)
        rotation = _Rotation(
            at=now if at is None else at,
            client_id=client_id,
            family=family,
            refresh_hash=hash_token(issued.refresh_token or ""),
            access_hash=hash_token(issued.access_token),
            created_at=int(now),
        )
        self._rotations[old_hash] = rotation
        self._rotated_access[rotation.access_hash] = old_hash

    def _retry_grace(self, old_hash: str, client_id: str) -> _Rotation | None:
        rotation = self._rotations.get(old_hash)
        if rotation is None or rotation.used or rotation.client_id != client_id:
            return None
        if time.time() - rotation.at > RETRY_GRACE_SECONDS:
            return None
        if not self.db.token_live(rotation.refresh_hash):
            return None
        return rotation

    def access_used(self, token: str) -> None:
        if not self._rotated_access:
            return
        old = self._rotated_access.pop(hash_token(token), None)
        rotation = self._rotations.get(old) if old else None
        if rotation is not None:
            rotation.used = True

    def _issue(
        self,
        client_id: str,
        sub: str,
        scopes: list[str],
        resource: str | None,
        family: str,
        *,
        auth_time: int,
        event: str = "tokens_issued",
    ) -> OAuthToken:
        now = int(time.time())
        access = secrets.token_urlsafe(32)
        refresh = secrets.token_urlsafe(32)
        resource = resource or self.settings.mcp_url
        access_ttl = self._ttl("access_token_ttl")
        assistants.note_sign_in(self.db, sub, client_id, family)
        self.db.save_token(
            access,
            kind="access",
            client_id=client_id,
            sub=sub,
            scopes=scopes,
            resource=resource,
            family=family,
            expires_at=now + access_ttl,
            auth_time=auth_time,
        )
        self.db.save_token(
            refresh,
            kind="refresh",
            client_id=client_id,
            sub=sub,
            scopes=scopes,
            resource=resource,
            family=family,
            expires_at=now + self._ttl("refresh_token_ttl"),
            auth_time=auth_time,
        )
        self.db.audit(event, sub=sub, client_id=client_id)
        return OAuthToken(
            access_token=access,
            token_type="Bearer",
            expires_in=access_ttl,
            scope=" ".join(scopes) if scopes else None,
            refresh_token=refresh,
        )

    async def load_access_token(self, token: str) -> AccessToken | None:
        row = self.db.get_token(token, "access")
        if row is None or row["expires_at"] < int(time.time()):
            return None
        self.access_used(token)
        user = self.db.get_user(row["sub"])
        if user is None:
            return None
        if user.get("disabled_at"):
            self.db.revoke_family(row["family"])
            self.db.audit("disabled_user_refused", sub=row["sub"], client_id=row["client_id"])
            return None
        if not self.settings.grants_access(user.get("groups")):
            self.db.revoke_family(row["family"])
            self.db.audit("not_in_group_refused", sub=row["sub"], client_id=row["client_id"])
            return None
        return AccessToken(
            token=token,
            client_id=row["client_id"],
            scopes=row["scopes"],
            expires_at=row["expires_at"],
            resource=row["resource"],
            subject=row["sub"],
            claims={"iss": self.settings.public_url},
        )

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        kind = "refresh" if isinstance(token, RefreshToken) else "access"
        row = self.db.get_token(token.token, kind)
        if row:
            self.db.revoke_family(row["family"])
            self.db.audit("tokens_revoked", sub=row["sub"], client_id=row["client_id"])


class HashedSecretAuthenticator(ClientAuthenticator):
    def __init__(self, provider: GatewayAuthProvider):
        super().__init__(provider)
        self.gateway_provider = provider

    async def authenticate_request(self, request: Request) -> OAuthClientInformationFull:
        form_data = await request.form()
        client_id = form_data.get("client_id")
        if not client_id or not isinstance(client_id, str):
            raise AuthenticationError("Missing client_id")
        client = await self.provider.get_client(client_id)
        if not client:
            raise AuthenticationError("Invalid client_id")

        presented: str | None = None
        method = client.token_endpoint_auth_method
        if method == "client_secret_basic":
            header = request.headers.get("Authorization", "")
            if not header.startswith("Basic "):
                raise AuthenticationError("Missing or invalid Basic authentication in Authorization header")
            try:
                decoded = base64.b64decode(header[6:]).decode("utf-8")
                basic_id, presented = decoded.split(":", 1)
            except (ValueError, UnicodeDecodeError, binascii.Error) as exc:
                raise AuthenticationError("Invalid Basic authentication header") from exc
            if unquote(basic_id) != client_id:
                raise AuthenticationError("Client ID mismatch in Basic auth")
            presented = unquote(presented)
        elif method == "client_secret_post":
            raw = form_data.get("client_secret")
            presented = raw if isinstance(raw, str) else None
        elif method == "none":
            presented = None
        else:
            raise AuthenticationError(f"Unsupported auth method: {method}")

        stored = self.gateway_provider.client_secret_hash(client_id)
        if method != "none":
            if not stored:
                raise AuthenticationError(
                    "Client is registered for secret-based authentication but has no stored secret"
                )
            if not presented:
                raise AuthenticationError("Client secret is required")
            if not hmac.compare_digest(hash_token(presented).encode(), stored.encode()):
                raise AuthenticationError("Invalid client_secret")
            if client.client_secret_expires_at and client.client_secret_expires_at < int(time.time()):
                raise AuthenticationError("Client secret has expired")
        return client
