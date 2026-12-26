from __future__ import annotations

import asyncio
import ipaddress
import logging
import socket
import time
from collections import OrderedDict
from typing import Any
from urllib.parse import urlsplit

import httpx
from starlette.requests import Request
from starlette.responses import Response

from .avatars import sniff
from .decks import DeckError
from .digits import is_digits
from .pages import browser_session

logger = logging.getLogger(__name__)

MAX_BYTES = 2 * 1024 * 1024
FETCH_TIMEOUT = 10.0
KEEP = 64
KEEP_SECONDS = 3600.0
FACES = ("front", "back")
_KEPT: OrderedDict[str, tuple[float, bytes, str]] = OrderedDict()


_LISTED: dict[str, dict[int, tuple[str, str]]] = {}
LISTED_MAX = 1000


def remember(sub: str, items: list[dict[str, Any]]) -> None:
    mine = _LISTED.setdefault(sub, {})
    for i in items:
        cid = i.get("id")
        if isinstance(cid, int) and not isinstance(cid, bool):
            mine[cid] = (str(i.get("frontImageUrl") or ""), str(i.get("backImageUrl") or ""))
    while len(mine) > LISTED_MAX:
        mine.pop(next(iter(mine)))


def forget(sub: str) -> None:
    _LISTED.pop(sub, None)


def picture_url(deck: Any, custom_card_id: int, face: str) -> str:
    for c in getattr(deck, "custom_cards", []) or []:
        if c.custom_card_id == custom_card_id:
            return (c.back_image_url if face == "back" else c.image_url) or ""
    return ""


def _public_host(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError:
        return False
    addrs = {info[4][0] for info in infos}
    return bool(addrs) and all(ipaddress.ip_address(a.split("%")[0]).is_global for a in addrs)


async def fetch(url: str, http: httpx.AsyncClient | None = None) -> tuple[bytes, str] | None:
    hit = _KEPT.get(url)
    if hit and hit[0] > time.monotonic():
        _KEPT.move_to_end(url)
        return hit[1], hit[2]
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        return None
    try:
        port = parts.port
    except ValueError:
        return None
    if port not in (None, 443):
        return None
    if not await asyncio.to_thread(_public_host, parts.hostname):
        return None
    client = http or httpx.AsyncClient(timeout=FETCH_TIMEOUT, follow_redirects=False, trust_env=False)
    buf = bytearray()
    try:
        async with asyncio.timeout(FETCH_TIMEOUT):
            async with client.stream("GET", url, headers={"Accept": "image/*"}) as resp:
                if resp.status_code != 200:
                    return None
                async for chunk in resp.aiter_bytes():
                    buf += chunk
                    if len(buf) > MAX_BYTES:
                        return None
    except TimeoutError:
        logger.info("a custom card picture took longer than %s s", FETCH_TIMEOUT)
        return None
    except httpx.HTTPError as exc:
        logger.info("could not fetch a custom card picture: %s", type(exc).__name__)
        return None
    finally:
        if http is None:
            await client.aclose()
    kind = sniff(bytes(buf))
    if kind is None:
        return None
    _KEPT[url] = (time.monotonic() + KEEP_SECONDS, bytes(buf), kind)
    _KEPT.move_to_end(url)
    while len(_KEPT) > KEEP:
        _KEPT.popitem(last=False)
    return bytes(buf), kind


def add_custom_picture_routes(server: Any, state: Any) -> None:
    async def _serve(url: str) -> Response:
        got = await fetch(url, getattr(state, "custom_picture_http", None)) if url else None
        if got is None:
            return Response(status_code=404, headers={"Cache-Control": "no-store"})
        data, kind = got
        return Response(
            data,
            media_type=kind,
            headers={
                "Cache-Control": "private, max-age=3600",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'; sandbox",
            },
        )

    @server.custom_route(
        "/lists/api/custom_picture/{custom_card_id}", methods=["GET"], include_in_schema=False
    )
    async def listed_picture(request: Request) -> Response:
        sub, _sid = browser_session(state, request)
        if not sub:
            return Response(status_code=401, headers={"Cache-Control": "no-store"})
        raw_id = str(request.path_params["custom_card_id"])
        face = request.query_params.get("face") or "front"
        if not is_digits(raw_id) or face not in FACES:
            return Response(status_code=404, headers={"Cache-Control": "no-store"})
        front, back = _LISTED.get(sub, {}).get(int(raw_id), ("", ""))
        return await _serve(back if face == "back" else front)

    @server.custom_route(
        "/decks/api/custom_picture/{deck_id}/{custom_card_id}", methods=["GET"], include_in_schema=False
    )
    async def custom_picture(request: Request) -> Response:
        sub, _sid = browser_session(state, request)
        if not sub:
            return Response(status_code=401, headers={"Cache-Control": "no-store"})
        raw_id = str(request.path_params["custom_card_id"])
        face = request.query_params.get("face") or "front"
        if not is_digits(raw_id) or face not in FACES:
            return Response(status_code=404, headers={"Cache-Control": "no-store"})
        try:
            deck = await state.decks.get_deck(sub, str(request.path_params["deck_id"]))
        except DeckError:
            return Response(status_code=404, headers={"Cache-Control": "no-store"})
        return await _serve(picture_url(deck, int(raw_id), face))
