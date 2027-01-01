from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import re
import secrets
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote, urlencode

import httpx
from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import KeySet
from joserfc.jws import JWSRegistry

logger = logging.getLogger(__name__)

ALLOWED_ALGS = ["RS256", "RS384", "RS512", "ES256", "ES384", "ES512", "PS256"]
TOKEN_AUTH_METHODS = ("client_secret_post", "client_secret_basic")
DEFAULT_GROUPS_CLAIM = "groups"
MAX_GROUPS = 200
MAX_GROUP_LEN = 200
MAX_GROUPS_CLAIM_LEN = 200


def _id_token_registry() -> JWSRegistry:
    registry = JWSRegistry(algorithms=ALLOWED_ALGS)
    registry.max_header_length = 16 * 1024
    registry.max_signature_length = 4 * 1024
    registry.max_payload_length = 2 * 1024 * 1024
    return registry


ID_TOKEN_REGISTRY = _id_token_registry()


class OIDCError(Exception):
    def __init__(self, message: str, reason: str = "other"):
        super().__init__(message)
        self.reason = reason


_ERROR_CODE = re.compile(r"[A-Za-z0-9_.-]{1,40}")


def _idp_error_code(resp: httpx.Response) -> str | None:
    try:
        error = resp.json().get("error")
    except (ValueError, AttributeError):
        return None
    return error if isinstance(error, str) and _ERROR_CODE.fullmatch(error) else None


def _jwt_alg(token: str) -> str | None:
    try:
        head = token.split(".", 1)[0]
        alg = json.loads(base64.urlsafe_b64decode(head + "=" * (-len(head) % 4))).get("alg")
    except (ValueError, AttributeError, TypeError):
        return None
    return alg if isinstance(alg, str) and _ERROR_CODE.fullmatch(alg) else None


class IdPUnavailable(OIDCError):
    def __init__(self, message: str, reason: str = "unreachable"):
        super().__init__(message, reason)


@dataclass
class Identity:
    sub: str
    email: str | None
    name: str | None
    preferred_username: str | None
    groups: list[str]
    raw_claims: dict[str, Any]
    idp_access_token: str | None = field(default=None, repr=False)
    idp_access_expires_at: int | None = field(default=None, repr=False)
    idp_refresh_token: str | None = field(default=None, repr=False)


@dataclass
class IdPTokens:
    access_token: str | None = field(default=None, repr=False)
    access_expires_at: int | None = None
    refresh_token: str | None = field(default=None, repr=False)
    id_claims: dict[str, Any] | None = field(default=None, repr=False)


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    return verifier, challenge


class OIDCClient:
    def __init__(
        self,
        issuer: str,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        scopes: str,
        *,
        http: httpx.AsyncClient | None = None,
        groups_claim: str = DEFAULT_GROUPS_CLAIM,
        token_auth_method: str = "client_secret_post",
    ):
        self.issuer = issuer.rstrip("/")
        self.client_id = client_id
        self._client_secret = client_secret
        self.redirect_uri = redirect_uri
        self.scopes = scopes
        self.groups_claim = validate_groups_claim(groups_claim)
        if token_auth_method not in TOKEN_AUTH_METHODS:
            raise ValueError(f"token_auth_method must be one of {', '.join(TOKEN_AUTH_METHODS)}")
        self.token_auth_method = token_auth_method
        self._http = http or httpx.AsyncClient(timeout=httpx.Timeout(15.0))
        self._metadata: dict[str, Any] | None = None
        self._metadata_at = 0.0
        self._jwks: KeySet | None = None
        self._jwks_at = 0.0

    async def aclose(self) -> None:
        await self._http.aclose()

    async def metadata(self) -> dict[str, Any]:
        if self._metadata and time.time() - self._metadata_at < 3600:
            return self._metadata
        url = f"{self.issuer}/.well-known/openid-configuration"
        try:
            resp = await self._http.get(url)
            resp.raise_for_status()
            data = resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise OIDCError(
                f"cannot load identity-provider metadata from {url}: {exc}", "unreachable"
            ) from exc
        issuer = str(data.get("issuer", "")).rstrip("/")
        if issuer != self.issuer:
            raise OIDCError(
                f"identity-provider metadata issuer {issuer!r} does not match configured {self.issuer!r}"
            )
        for key in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
            if not data.get(key):
                raise OIDCError(f"identity-provider metadata lacks {key}")
        self._metadata, self._metadata_at = data, time.time()
        return data

    async def jwks(self, *, force: bool = False) -> KeySet:
        if self._jwks and not force and time.time() - self._jwks_at < 3600:
            return self._jwks
        meta = await self.metadata()
        try:
            resp = await self._http.get(meta["jwks_uri"])
            resp.raise_for_status()
            self._jwks = KeySet.import_key_set(resp.json())
        except (httpx.HTTPError, ValueError, JoseError) as exc:
            raise OIDCError(f"cannot load identity-provider signing keys: {exc}", "unreachable") from exc
        self._jwks_at = time.time()
        return self._jwks

    async def authorization_url(
        self,
        *,
        state: str,
        nonce: str,
        code_challenge: str,
        prompt: str | None = None,
        max_age: int | None = None,
    ) -> str:
        meta = await self.metadata()
        params = {
            "response_type": "code",
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
            "scope": self.scopes,
            "state": state,
            "nonce": nonce,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
        if prompt:
            params["prompt"] = prompt
        if max_age is not None:
            params["max_age"] = str(int(max_age))
        return f"{meta['authorization_endpoint']}?{urlencode(params)}"

    async def exchange_code(self, code: str, code_verifier: str, nonce: str) -> Identity:
        from . import dbwait

        await dbwait.before_side_effect()
        meta = await self.metadata()
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": self.redirect_uri,
            "code_verifier": code_verifier,
        }
        headers = self._token_auth(form)
        try:
            resp = await self._http.post(meta["token_endpoint"], data=form, headers=headers)
        except httpx.HTTPError as exc:
            raise OIDCError(f"token request to identity provider failed: {exc}", "unreachable") from exc
        if resp.status_code != 200:
            code = _idp_error_code(resp)
            if code in ("invalid_client", "unauthorized_client") or (
                code is None and resp.status_code == 401
            ):
                reason = "client"
            elif code == "invalid_grant":
                reason = "grant"
            elif resp.status_code >= 500:
                reason = "unreachable"
            else:
                reason = "other"
            raise OIDCError(
                "identity provider rejected the code exchange "
                f"(HTTP {resp.status_code}{f', {code}' if code else ''})",
                reason,
            )
        try:
            body = resp.json()
        except ValueError as exc:
            raise OIDCError("identity provider returned a non-JSON token response", "unreachable") from exc
        id_token = body.get("id_token") if isinstance(body, dict) else None
        if not isinstance(id_token, str):
            raise OIDCError("identity provider returned no id_token; is the 'openid' scope enabled?")
        try:
            claims = await self._validate_id_token(id_token, nonce)
        except OIDCError as exc:
            if exc.reason == "other":
                exc.reason = "id_token"
            raise
        _log_large_tokens(id_token, claims, body.get("access_token"))

        tokens = _token_fields(body)
        identity = Identity(
            idp_access_token=tokens.access_token,
            idp_access_expires_at=tokens.access_expires_at,
            idp_refresh_token=tokens.refresh_token,
            sub=str(claims["sub"]),
            email=_opt_str(claims.get("email")),
            name=_opt_str(claims.get("name")),
            preferred_username=_opt_str(claims.get("preferred_username")),
            groups=resolve_groups(claims, self.groups_claim),
            raw_claims=claims,
        )
        access_token = body.get("access_token")
        if (
            meta.get("userinfo_endpoint")
            and isinstance(access_token, str)
            and (identity.email is None or not identity.groups)
        ):
            try:
                ui = await self._userinfo_request(meta["userinfo_endpoint"], access_token)
                if ui.status_code == 200:
                    info = ui.json()
                    if str(info.get("sub")) == identity.sub:
                        identity.email = identity.email or _opt_str(info.get("email"))
                        identity.name = identity.name or _opt_str(info.get("name"))
                        identity.preferred_username = identity.preferred_username or _opt_str(
                            info.get("preferred_username")
                        )
                        identity.groups = identity.groups or resolve_groups(info, self.groups_claim)
            except (httpx.HTTPError, ValueError):
                logger.warning("userinfo lookup failed; continuing with ID token claims only")
        return identity

    def _token_auth(self, form: dict[str, str]) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self.token_auth_method == "client_secret_basic":
            headers["Authorization"] = basic_auth_header(self.client_id, self._client_secret)
        else:
            form["client_id"] = self.client_id
            form["client_secret"] = self._client_secret
        return headers

    async def refresh(self, refresh_token: str) -> IdPTokens | None:
        from . import dbwait

        await dbwait.before_side_effect()
        try:
            meta = await self.metadata()
        except OIDCError as exc:
            raise IdPUnavailable(str(exc)) from exc
        form = {"grant_type": "refresh_token", "refresh_token": refresh_token}
        headers = self._token_auth(form)
        try:
            resp = await self._http.post(meta["token_endpoint"], data=form, headers=headers)
        except httpx.HTTPError as exc:
            raise IdPUnavailable(
                f"refresh request to identity provider failed: {type(exc).__name__}"
            ) from exc
        if resp.status_code in (400, 401):
            try:
                error = resp.json().get("error")
            except (ValueError, AttributeError):
                error = None
            if error == "invalid_grant":
                return None
            raise IdPUnavailable(
                f"identity provider refused the refresh with HTTP {resp.status_code} ({str(error)[:40]})"
            )
        if resp.status_code != 200:
            raise IdPUnavailable(f"identity provider answered the refresh with HTTP {resp.status_code}")
        try:
            body = resp.json()
        except ValueError as exc:
            raise IdPUnavailable("identity provider returned a non-JSON refresh response") from exc
        if not isinstance(body, dict) or not isinstance(body.get("access_token"), str):
            raise IdPUnavailable("identity provider refresh response has no access_token")
        tokens = _token_fields(body)
        tokens.refresh_token = tokens.refresh_token or refresh_token
        id_token = body.get("id_token")
        if isinstance(id_token, str):
            try:
                tokens.id_claims = await self._validate_id_token(id_token, None)
            except OIDCError as exc:
                raise IdPUnavailable(str(exc)) from exc
        return tokens

    async def userinfo(
        self, access_token: str, *, params: dict[str, str] | None = None
    ) -> dict[str, Any] | None:
        try:
            meta = await self.metadata()
        except OIDCError as exc:
            raise IdPUnavailable(str(exc)) from exc
        endpoint = meta.get("userinfo_endpoint")
        if not endpoint:
            raise IdPUnavailable("identity-provider metadata lacks userinfo_endpoint")
        for attempt in range(2):
            try:
                resp = await self._userinfo_request(endpoint, access_token, params)
                break
            except httpx.TransportError as exc:
                if attempt:
                    raise IdPUnavailable(f"userinfo request failed: {type(exc).__name__}") from exc
                await asyncio.sleep(USERINFO_RETRY_DELAY)
            except httpx.HTTPError as exc:
                raise IdPUnavailable(f"userinfo request failed: {type(exc).__name__}") from exc
        if resp.status_code in (401, 403):
            return None
        if resp.status_code != 200:
            hint = (
                f"; the access token is {len(access_token)} bytes, more than the provider or a proxy "
                "in front of it accepts, so remove what makes it big (see the 'unusually large "
                "tokens' warning)"
                if resp.status_code in (400, 413, 431) and len(access_token) >= LARGE_TOKEN_BYTES
                else ""
            )
            raise IdPUnavailable(f"identity provider answered userinfo with HTTP {resp.status_code}{hint}")
        try:
            info = resp.json()
        except ValueError as exc:
            raise IdPUnavailable("identity provider returned non-JSON userinfo") from exc
        if not isinstance(info, dict):
            raise IdPUnavailable("identity provider returned non-object userinfo")
        return info

    async def uploaded_picture(self, access_token: str) -> str | None:
        info = await self.userinfo(access_token, params={"mtg_picture": "1"})
        value = (info or {}).get("mtg_picture")
        return value if isinstance(value, str) else None

    async def _userinfo_request(
        self, endpoint: str, access_token: str, params: dict[str, str] | None = None
    ) -> httpx.Response:
        if len(access_token) <= HEADER_TOKEN_MAX:
            return await self._http.get(
                endpoint,
                params=params,
                headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"},
            )
        return await self._http.post(
            endpoint,
            params=params,
            data={"access_token": access_token},
            headers={"Accept": "application/json"},
        )

    async def _validate_id_token(self, id_token: str, nonce: str | None) -> dict[str, Any]:
        alg = _jwt_alg(id_token)
        if alg is not None and alg not in ALLOWED_ALGS:
            raise OIDCError(
                f"ID token validation failed: it is signed with {alg}, which the gateway refuses; "
                "give the provider a signing key (RS256 or ES256)"
            )
        last_exc: Exception | None = None
        for attempt in range(2):
            keys = await self.jwks(force=attempt == 1)
            try:
                token = jwt.decode(id_token, keys, registry=ID_TOKEN_REGISTRY)
                registry = jwt.JWTClaimsRegistry(
                    iss={"essential": True, "value": self.issuer},
                    aud={"essential": True, "value": self.client_id},
                    sub={"essential": True},
                    exp={"essential": True},
                    iat={"essential": True},
                    leeway=60,
                    **({"nonce": {"essential": True, "value": nonce}} if nonce is not None else {}),
                )
                claims = dict(token.claims)
                claims["iss"] = str(claims.get("iss", "")).rstrip("/")
                registry.validate(claims)
                aud = claims.get("aud")
                if isinstance(aud, list) and len(aud) > 1 and claims.get("azp") != self.client_id:
                    raise OIDCError("ID token validation failed: azp does not name this client")
                return claims
            except JoseError as exc:
                last_exc = exc
                continue
        detail = getattr(last_exc, "description", "") if isinstance(last_exc, JoseError) else ""
        raise OIDCError(
            f"ID token validation failed: {type(last_exc).__name__}"
            + (f" ({str(detail)[:100]})" if detail else "")
        )


LARGE_TOKEN_BYTES = 16 * 1024
HEADER_TOKEN_MAX = 7 * 1024
USERINFO_RETRY_DELAY = 0.25


def _safe_name(name: str) -> str:
    return "".join(c if 32 < ord(c) < 127 else "?" for c in name[:40])


def _log_large_tokens(id_token: str, claims: dict[str, Any], access_token: Any) -> None:
    access_len = len(access_token) if isinstance(access_token, str) else 0
    if len(id_token) < LARGE_TOKEN_BYTES and access_len < LARGE_TOKEN_BYTES:
        return
    sizes = sorted(
        ((len(json.dumps(v, separators=(",", ":"))), _safe_name(str(k))) for k, v in claims.items()),
        reverse=True,
    )
    biggest = ", ".join(f"{name}={size} bytes" for size, name in sizes[:5])
    logger.warning(
        "identity provider issued unusually large tokens (ID token %d bytes, access token %d bytes); "
        "largest ID token claims: %s. Look for the scope or property mapping that adds them "
        "(a 'picture' claim holding an embedded image: see docs/IDP-AUTHENTIK.md, Troubleshooting)",
        len(id_token),
        access_len,
        biggest,
    )


def basic_auth_header(client_id: str, client_secret: str) -> str:
    userpass = f"{quote(client_id, safe='')}:{quote(client_secret, safe='')}"
    return "Basic " + base64.b64encode(userpass.encode("ascii")).decode("ascii")


def validate_groups_claim(path: str) -> str:
    if not isinstance(path, str) or not path.strip():
        raise ValueError("groups claim must not be empty")
    if path != path.strip():
        raise ValueError("groups claim must not have leading or trailing whitespace")
    if len(path) > MAX_GROUPS_CLAIM_LEN:
        raise ValueError(f"groups claim must be at most {MAX_GROUPS_CLAIM_LEN} characters")
    if any(seg == "" for seg in path.split(".")):
        raise ValueError("groups claim must not start or end with a dot or contain '..'")
    return path


def groups_claim_present(claims: Any, path: str) -> bool:
    if isinstance(claims, dict) and path in claims:
        return True
    node = claims
    for segment in path.split("."):
        if not isinstance(node, dict) or segment not in node:
            return False
        node = node[segment]
    return True


def resolve_groups(claims: Any, path: str) -> list[str]:
    if isinstance(claims, dict) and path in claims:
        node: Any = claims[path]
    else:
        node = claims
        for segment in path.split("."):
            if not isinstance(node, dict) or segment not in node:
                return []
            node = node[segment]
    if isinstance(node, str):
        candidates: list[Any] = [node]
    elif isinstance(node, list):
        candidates = node
    elif isinstance(node, dict):
        candidates = [key for key, value in node.items() if value]
    else:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for name in candidates:
        if not isinstance(name, str) or not name.strip() or len(name) > MAX_GROUP_LEN or name in seen:
            continue
        seen.add(name)
        out.append(name)
        if len(out) >= MAX_GROUPS:
            break
    return out


def _token_fields(body: dict[str, Any]) -> IdPTokens:
    access = body.get("access_token")
    refresh = body.get("refresh_token")
    expires_in = body.get("expires_in")
    expires_at = None
    if isinstance(expires_in, (int, float)) and not isinstance(expires_in, bool) and expires_in > 0:
        expires_at = int(time.time()) + int(min(expires_in, 366 * 86400))
    return IdPTokens(
        access_token=access if isinstance(access, str) and access else None,
        access_expires_at=expires_at,
        refresh_token=refresh if isinstance(refresh, str) and refresh else None,
    )


def _opt_str(v: Any) -> str | None:
    return v if isinstance(v, str) and v else None
