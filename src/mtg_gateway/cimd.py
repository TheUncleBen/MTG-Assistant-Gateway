from __future__ import annotations

import asyncio
import concurrent.futures
import functools
import ipaddress
import json
import logging
import re
import socket
import time
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlparse, urlunparse

import httpx
from mcp.shared.auth import OAuthClientInformationFull
from pydantic import AnyUrl

logger = logging.getLogger(__name__)

MAX_DOCUMENT_BYTES = 64 * 1024
FETCH_TIMEOUT = 5.0
DNS_TIMEOUT = 2.0
MIN_TTL = 300
MAX_TTL = 86400
DEFAULT_TTL = 3600
FAILURE_TTL = 60
MAX_CONCURRENT_FETCHES = 8
SITE_FETCHES_PER_MINUTE = 10
GLOBAL_FETCHES_PER_MINUTE = 60
MAX_REDIRECT_URIS = 20
MAX_REDIRECT_URI_LEN = 2000
MAX_RECORD_BYTES = 8 * 1024
REQUIRED_FIELDS = ("client_id", "client_name", "redirect_uris")

Resolver = Callable[[str], Awaitable[list[str]]]


class CimdError(Exception): ...


class CimdThrottled(CimdError): ...


class CimdBusy(CimdThrottled): ...


class CimdUnavailable(CimdError): ...


class CimdDnsTimeout(CimdUnavailable): ...


class CimdHeldBack(CimdUnavailable): ...


def is_cimd_client_id(client_id: str) -> bool:
    if len(client_id) > 512 or not client_id.isascii():
        return False
    try:
        p = urlparse(client_id)
        port = p.port
    except ValueError:
        return False
    return (
        p.scheme == "https"
        and bool(p.hostname)
        and _plausible_host(p.hostname or "")
        and p.path not in ("", "/")
        and not p.username
        and not p.password
        and not p.fragment
        and not p.query
        and "?" not in client_id
        and (port in (None, 443))
    )


_SECOND_LEVEL_SUFFIXES = frozenset(
    (
        "ac",
        "co",
        "com",
        "edu",
        "gob",
        "gov",
        "govt",
        "ltd",
        "mil",
        "ne",
        "net",
        "nic",
        "or",
        "org",
        "plc",
        "sch",
    )
)


def site_of(host: str) -> str:
    labels = host.lower().rstrip(".").split(".")
    if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in _SECOND_LEVEL_SUFFIXES:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


_site = site_of


NAT64_PREFIXES = (ipaddress.ip_network("64:ff9b::/96"), ipaddress.ip_network("64:ff9b:1::/48"))
SIIT_TRANSLATED = ipaddress.ip_network("::ffff:0:0:0/96")
GLOBAL_UNICAST_V6 = ipaddress.ip_network("2000::/3")


def _embedded_ipv4(addr: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    if addr.ipv4_mapped is not None:
        return addr.ipv4_mapped
    if addr in SIIT_TRANSLATED:
        return ipaddress.IPv4Address(int(addr) & 0xFFFFFFFF)
    if int(addr) < 2**32:
        return ipaddress.IPv4Address(int(addr))
    if any(addr in net for net in NAT64_PREFIXES):
        return ipaddress.IPv4Address(int(addr) & 0xFFFFFFFF)
    if addr.sixtofour is not None:
        return addr.sixtofour
    return None


def _address_is_public(ip: str) -> bool:
    addr: ipaddress.IPv4Address | ipaddress.IPv6Address = ipaddress.ip_address(ip)
    if isinstance(addr, ipaddress.IPv6Address):
        if addr.teredo is not None:
            return False
        embedded = _embedded_ipv4(addr)
        if embedded is not None:
            addr = embedded
        elif addr not in GLOBAL_UNICAST_V6:
            return False
    return addr.is_global and not addr.is_multicast and not addr.is_private and not addr.is_reserved


def _retrieve(fut: asyncio.Future) -> None:
    if not fut.cancelled():
        fut.exception()


async def default_resolver(host: str, executor: concurrent.futures.Executor | None = None) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.run_in_executor(
        executor, functools.partial(socket.getaddrinfo, host, 443, type=socket.SOCK_STREAM)
    )
    return sorted({info[4][0] for info in infos})


_HOSTNAME = re.compile(r"^(?!-)[A-Za-z0-9-]{1,63}(?<!-)(\.(?!-)[A-Za-z0-9-]{1,63}(?<!-))*\.?$")


def _plausible_host(host: str) -> bool:
    if len(host) > 253:
        return False
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return bool(_HOSTNAME.match(host))


def _is_loopback(host: str) -> bool:
    if host.lower().rstrip(".") == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _same_host(a: str, b: str) -> bool:
    try:
        return ipaddress.ip_address(a) == ipaddress.ip_address(b)
    except ValueError:
        return a.lower().rstrip(".") == b.lower().rstrip(".")


def check_redirect_uri(uri: str) -> str | None:
    if any(ch == "\\" or ch.isspace() or not ch.isprintable() for ch in uri):
        return f"redirect URI contains a backslash, whitespace or a control character: {uri[:80]!r}"
    try:
        parsed = urlparse(uri)
        host = parsed.hostname
        _ = parsed.port
    except ValueError:
        return f"redirect URI is malformed: {uri[:80]}"
    if "@" in parsed.netloc or parsed.username is not None or parsed.password is not None:
        return f"redirect URI must not contain a user name or password: {uri[:80]}"
    if not host or not _plausible_host(host):
        return f"redirect URI must name a host: {uri[:80]}"
    try:
        normalised = AnyUrl(uri)
    except ValueError:
        return f"redirect URI is malformed: {uri[:80]}"
    if not _same_host((normalised.host or "").strip("[]"), host) or normalised.scheme != parsed.scheme:
        return f"redirect URI is ambiguous: {uri[:80]}"
    if parsed.scheme == "https":
        return None
    if parsed.scheme == "http" and _is_loopback(host):
        return None
    return f"redirect URI must be https, or http on localhost: {uri[:80]}"


CLIENT_NAME_MAX = 60


RESERVED_CLIENT_NAMES = ("browser", "this browser", "web browser")


def sanitise_client_name(name: str) -> str:
    clean = "".join(ch for ch in name if ch.isprintable())[:CLIENT_NAME_MAX]
    if clean.strip().casefold() in RESERVED_CLIENT_NAMES:
        clean = f"{clean.strip()} (app)"
    return clean


def _cache_ttl(cache_control: str | None) -> int:
    if cache_control:
        m = re.search(r"max-age=(\d+)", cache_control)
        if m:
            return max(MIN_TTL, min(MAX_TTL, int(m.group(1))))
    return DEFAULT_TTL


_SCOPE = re.compile(r"[\x21\x23-\x5b\x5d-\x7e]+(?: [\x21\x23-\x5b\x5d-\x7e]+)*")


def validate_document(url: str, doc: Any) -> dict[str, Any]:
    if not isinstance(doc, dict):
        raise CimdError("metadata document is not a JSON object")
    for field in REQUIRED_FIELDS:
        if not doc.get(field):
            raise CimdError(f"metadata document lacks {field}")
    if doc["client_id"] != url:
        raise CimdError("metadata document client_id does not match its URL")
    if not isinstance(doc["client_name"], str) or len(doc["client_name"]) > 200:
        raise CimdError("client_name must be a short string")
    client_name = sanitise_client_name(doc["client_name"])
    if not client_name.strip():
        raise CimdError("client_name has no printable characters")
    uris = doc["redirect_uris"]
    if not isinstance(uris, list) or not all(isinstance(u, str) for u in uris):
        raise CimdError("redirect_uris must be a list of strings")
    if len(uris) > MAX_REDIRECT_URIS:
        raise CimdError(f"at most {MAX_REDIRECT_URIS} redirect URIs")
    for uri in uris:
        if len(uri) > MAX_REDIRECT_URI_LEN:
            raise CimdError(f"redirect URI longer than {MAX_REDIRECT_URI_LEN} characters")
        problem = check_redirect_uri(uri)
        if problem:
            raise CimdError(problem)
    method = doc.get("token_endpoint_auth_method", "none")
    if method != "none":
        raise CimdError(f"token_endpoint_auth_method {method!r} is not supported; only public clients")
    grants = doc.get("grant_types") or ["authorization_code"]
    if not isinstance(grants, list) or not all(isinstance(g, str) for g in grants):
        raise CimdError("grant_types must be a list of strings")
    if "authorization_code" not in grants:
        raise CimdError("grant_types must include authorization_code")
    responses = doc.get("response_types") or ["code"]
    if not isinstance(responses, list) or not all(isinstance(r, str) for r in responses):
        raise CimdError("response_types must be a list of strings")
    if "code" not in responses:
        raise CimdError("response_types must include code")
    scope = doc.get("scope")
    if scope is not None and not isinstance(scope, str):
        raise CimdError("scope must be a string")
    record: dict[str, Any] = {
        "client_id": url,
        "client_name": client_name,
        "redirect_uris": uris,
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
    }
    for key in ("client_uri", "logo_uri", "policy_uri", "tos_uri"):
        value = doc.get(key)
        if isinstance(value, str) and value.startswith("https://") and len(value) <= 512:
            try:
                AnyUrl(value)
            except ValueError:
                continue
            record[key] = value
    if scope:
        if len(scope) > 1000:
            raise CimdError("scope is too long")
        if not _SCOPE.fullmatch(scope):
            raise CimdError("scope must be space-separated scope tokens (RFC 6749 section 3.3)")
        record["scope"] = scope
    if len(json.dumps(record)) > MAX_RECORD_BYTES:
        raise CimdError("client metadata is too large")
    try:
        json.dumps(record, ensure_ascii=False).encode("utf-8")
    except UnicodeEncodeError as exc:
        raise CimdError("client metadata is not valid text") from exc
    try:
        OAuthClientInformationFull.model_validate(record)
    except ValueError as exc:
        raise CimdError("client metadata is not a valid client description") from exc
    return record


class CimdFetcher:
    def __init__(
        self,
        *,
        http: httpx.AsyncClient | None = None,
        resolver: Resolver | None = None,
        allowed_hosts: list[str] | None = None,
        timeout: float = FETCH_TIMEOUT,
    ):
        self._http = http or httpx.AsyncClient(
            timeout=httpx.Timeout(timeout), follow_redirects=False, trust_env=False
        )
        self._resolver = resolver
        self._dns_new = concurrent.futures.ThreadPoolExecutor(4, thread_name_prefix="cimd-dns-new")
        self._dns_known = concurrent.futures.ThreadPoolExecutor(4, thread_name_prefix="cimd-dns-known")
        self.timeout = timeout
        self.allowed_hosts = [h.lower() for h in allowed_hosts or []]
        self._failures: dict[str, float] = {}
        self._host_failures: dict[str, float] = {}
        self._site_fetches: dict[str, list[float]] = {}
        self._all_fetches: list[float] = []
        self._gate = asyncio.Semaphore(MAX_CONCURRENT_FETCHES)
        self._site_locks: dict[str, asyncio.Lock] = {}
        self._site_users: dict[str, int] = {}
        self._known_gate = asyncio.Semaphore(MAX_CONCURRENT_FETCHES)
        self._url_locks: dict[str, asyncio.Lock] = {}
        self._url_users: dict[str, int] = {}
        self._known_dns_failures: dict[str, float] = {}
        self._known_resolving: set[str] = set()
        self._known_backoff: dict[str, float] = {}

    async def aclose(self) -> None:
        await self._http.aclose()
        self._dns_new.shutdown(wait=False, cancel_futures=True)
        self._dns_known.shutdown(wait=False, cancel_futures=True)

    async def _resolve(self, host: str, *, known: bool) -> list[str]:
        if not known:
            try:
                async with asyncio.timeout(DNS_TIMEOUT):
                    if self._resolver is not None:
                        return await self._resolver(host)
                    return await default_resolver(host, self._dns_new)
            except TimeoutError as exc:
                raise CimdDnsTimeout("cannot resolve client metadata host: timed out") from exc
        if host in self._known_resolving:
            raise CimdBusy("a lookup of this host is still running")
        self._known_resolving.add(host)
        loop = asyncio.get_running_loop()
        if self._resolver is not None:
            job: asyncio.Future = asyncio.ensure_future(self._resolver(host))
            job.add_done_callback(lambda j: (self._known_resolving.discard(host), _retrieve(j)))
        else:
            cf = self._dns_known.submit(socket.getaddrinfo, host, 443, type=socket.SOCK_STREAM)
            cf.add_done_callback(lambda _: loop.call_soon_threadsafe(self._known_resolving.discard, host))
            job = asyncio.wrap_future(cf)
            job.add_done_callback(_retrieve)
        try:
            async with asyncio.timeout(DNS_TIMEOUT):
                result = await asyncio.shield(job)
        except TimeoutError as exc:
            if self._resolver is None and cf.cancel():
                raise CimdBusy("metadata document fetcher is busy; try again later") from exc
            raise CimdDnsTimeout("cannot resolve client metadata host: timed out") from exc
        if self._resolver is not None:
            return result
        return sorted({info[4][0] for info in result})

    def _host_allowed(self, host: str) -> bool:
        if not self.allowed_hosts:
            return True
        host = host.lower()
        return any(host == h or host.endswith("." + h) for h in self.allowed_hosts)

    def _check_host_block(self, host: str, now: float) -> None:
        failed_at = self._host_failures.get(host)
        if failed_at is not None and now - failed_at < FAILURE_TTL:
            raise CimdThrottled("a metadata document on this host failed recently; not fetching yet")

    def _charge_budget(self, site: str, now: float) -> None:
        recent = [t for t in self._site_fetches.get(site, []) if now - t < 60]
        self._all_fetches = [t for t in self._all_fetches if now - t < 60]
        if len(recent) >= SITE_FETCHES_PER_MINUTE or len(self._all_fetches) >= GLOBAL_FETCHES_PER_MINUTE:
            self._site_fetches[site] = recent
            raise CimdThrottled("too many metadata document fetches; try again later")
        recent.append(now)
        self._site_fetches[site] = recent
        self._all_fetches.append(now)
        if len(self._site_fetches) > 1000:
            self._site_fetches = {k: v for k, v in self._site_fetches.items() if v and now - v[-1] < 60}

    async def fetch(self, url: str, *, known: bool = False) -> tuple[dict[str, Any], int]:
        if not is_cimd_client_id(url):
            raise CimdError("client_id is not an https URL with a path")
        now = time.monotonic()
        failed_at = self._failures.get(url)
        if failed_at is not None and now - failed_at < FAILURE_TTL:
            raise CimdThrottled("metadata document fetch failed recently; not retrying yet")
        host = (urlparse(url).hostname or "").lower().rstrip(".")
        site = _site(host)
        if not self._host_allowed(host):
            raise CimdError("client metadata host is not on the allowlist")
        try:
            ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            raise CimdError("client_id must use a hostname, not an IP address")
        if known:
            return await self._fetch_known(url, now)
        allowlisted = bool(self.allowed_hosts)
        if not allowlisted:
            self._check_host_block(host, now)
        lock = self._site_locks.setdefault(site, asyncio.Lock())
        self._site_users[site] = self._site_users.get(site, 0) + 1
        try:
            try:
                async with asyncio.timeout(self.timeout):
                    await lock.acquire()
                    try:
                        await self._gate.acquire()
                    except BaseException:
                        lock.release()
                        raise
            except TimeoutError as exc:
                raise CimdBusy("metadata document fetcher is busy; try again later") from exc
            try:
                if not allowlisted:
                    self._check_host_block(host, time.monotonic())
                async with asyncio.timeout(self.timeout):
                    return await self._fetch(url, site=site)
            except CimdThrottled:
                raise
            except TimeoutError as exc:
                raise CimdUnavailable("metadata document fetch timed out") from exc
            except CimdError:
                self._note_failure(url, now)
                if not allowlisted:
                    self._note_host_failure(host, now)
                raise
            finally:
                self._gate.release()
                lock.release()
        finally:
            self._site_users[site] -= 1
            if not self._site_users[site]:
                del self._site_users[site]
                del self._site_locks[site]

    def _known_held_back(self, url: str, host: str, now: float) -> None:
        unreachable_at = self._known_backoff.get(url)
        if unreachable_at is not None and now - unreachable_at < FAILURE_TTL:
            raise CimdHeldBack("metadata document server was unreachable recently; not retrying yet")
        failed_at = self._known_dns_failures.get(host)
        if failed_at is not None and now - failed_at < FAILURE_TTL:
            raise CimdHeldBack("client metadata host did not resolve recently; not retrying yet")

    async def _fetch_known(self, url: str, now: float) -> tuple[dict[str, Any], int]:
        host = (urlparse(url).hostname or "").lower().rstrip(".")
        self._known_held_back(url, host, now)
        lock = self._url_locks.setdefault(url, asyncio.Lock())
        self._url_users[url] = self._url_users.get(url, 0) + 1
        try:
            try:
                async with asyncio.timeout(self.timeout):
                    await lock.acquire()
                    try:
                        await self._known_gate.acquire()
                    except BaseException:
                        lock.release()
                        raise
            except TimeoutError as exc:
                raise CimdBusy("metadata document fetcher is busy; try again later") from exc
            try:
                self._known_held_back(url, host, time.monotonic())
                try:
                    async with asyncio.timeout(self.timeout):
                        return await self._fetch(url, known=True)
                except TimeoutError as exc:
                    raise CimdUnavailable("metadata document fetch timed out") from exc
            except (CimdBusy, CimdHeldBack):
                raise
            except CimdUnavailable as exc:
                now = time.monotonic()
                self._known_backoff[url] = now
                if len(self._known_backoff) > 1000:
                    self._known_backoff = {
                        u: t for u, t in self._known_backoff.items() if now - t < FAILURE_TTL
                    }
                if isinstance(exc, CimdDnsTimeout):
                    self._known_dns_failures[host] = now
                    if len(self._known_dns_failures) > 1000:
                        self._known_dns_failures = {
                            h: t for h, t in self._known_dns_failures.items() if now - t < FAILURE_TTL
                        }
                raise
            except CimdError:
                self._note_failure(url, now)
                raise
            finally:
                self._known_gate.release()
                lock.release()
        finally:
            self._url_users[url] -= 1
            if not self._url_users[url]:
                del self._url_users[url]
                del self._url_locks[url]

    def _note_host_failure(self, host: str, now: float) -> None:
        self._host_failures[host] = now
        if len(self._host_failures) > 1000:
            self._host_failures = {h: t for h, t in self._host_failures.items() if now - t < FAILURE_TTL}

    def _note_failure(self, url: str, now: float) -> None:
        self._failures[url] = now
        if len(self._failures) > 1000:
            self._failures = {u: t for u, t in self._failures.items() if now - t < FAILURE_TTL}

    async def _fetch(
        self, url: str, *, site: str | None = None, known: bool = False
    ) -> tuple[dict[str, Any], int]:
        host = urlparse(url).hostname or ""
        if not self._host_allowed(host):
            raise CimdError("client metadata host is not on the allowlist")
        try:
            ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            raise CimdError("client_id must use a hostname, not an IP address")
        try:
            addresses = await self._resolve(host, known=known)
        except OSError as exc:
            raise CimdUnavailable(f"cannot resolve client metadata host: {exc.__class__.__name__}") from exc
        if not addresses or not all(_address_is_public(a) for a in addresses):
            raise CimdError("client metadata host does not resolve to a public address")
        if site is not None:
            self._charge_budget(site, time.monotonic())
        pinned = ipaddress.ip_address(addresses[0])
        netloc = f"[{pinned}]" if pinned.version == 6 else str(pinned)
        pinned_url = urlunparse(urlparse(url)._replace(netloc=netloc))
        try:
            async with self._http.stream(
                "GET",
                pinned_url,
                headers={
                    "Host": host,
                    "Accept": "application/json",
                    "Accept-Encoding": "identity",
                    "User-Agent": "mtg-assistant-gateway cimd",
                },
                extensions={"sni_hostname": host},
            ) as resp:
                if resp.status_code in (408, 429) or resp.status_code >= 500:
                    raise CimdUnavailable(f"metadata document returned HTTP {resp.status_code}")
                if resp.status_code != 200:
                    raise CimdError(f"metadata document returned HTTP {resp.status_code}")
                if resp.headers.get("content-encoding", "").strip().lower() not in ("", "identity"):
                    raise CimdError("metadata document must not be compressed")
                ctype = resp.headers.get("content-type", "")
                if "json" not in ctype:
                    raise CimdError("metadata document is not JSON")
                body = bytearray()
                async for chunk in resp.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_DOCUMENT_BYTES:
                        raise CimdError("metadata document is too large")
                ttl = _cache_ttl(resp.headers.get("cache-control"))
        except httpx.TransportError as exc:
            raise CimdUnavailable(f"cannot fetch metadata document: {exc.__class__.__name__}") from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise CimdError(f"cannot fetch metadata document: {exc.__class__.__name__}") from exc
        try:
            doc = json.loads(bytes(body).decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError) as exc:
            raise CimdError("metadata document is not valid JSON") from exc
        return validate_document(url, doc), ttl
