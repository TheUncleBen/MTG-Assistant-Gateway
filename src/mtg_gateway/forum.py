from __future__ import annotations

import contextlib
import math
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from . import refusals
from .archidekt import ArchidektError
from .decklist import clean_text
from .decks import DeckError, archidekt_wait
from .digits import is_digits

if TYPE_CHECKING:
    from .decks import DeckService

THREADS_PER_PAGE = 20
MAX_PAGE = 500
THREAD_TYPES = {1: "global", 2: "sticky", 3: "news", 6: "features", 7: "contest"}
ORDERS = {"recent": "-updatedAt", "points": "-points"}
FORUM_CHANGED = (
    "Archidekt changed how its forum pages load, so the gateway can't list the forum right now. "
    "A thread still opens from its link or number, and the forum is on Archidekt's own site."
)
FORUM_TARGET_PREFIX = "forum:"


def target(thread_id: Any) -> str:
    tid = _thread_id(thread_id)
    return f"{FORUM_TARGET_PREFIX}{tid}"


def thread_of(target_id: str) -> int | None:
    raw = str(target_id or "")
    if raw.startswith(FORUM_TARGET_PREFIX) and is_digits(raw[len(FORUM_TARGET_PREFIX) :]):
        return int(raw[len(FORUM_TARGET_PREFIX) :])
    return None


def _thread_id(value: Any) -> int:
    raw = str(value or "").strip().rstrip("/")
    if "/forum/thread/" in raw:
        raw = raw.rsplit("/forum/thread/", 1)[1].split("?")[0].split("/")[0]
    if not is_digits(raw) or not 0 < int(raw) < 10**12:
        raise DeckError("invalid", "thread_id must be a forum thread's number or its link.")
    return int(raw)


def linked(decks: DeckService, sub: str) -> bool:
    return decks.db.get_link(sub) is not None


THREAD_NOT_FOUND = "That thread could not be found. It may have been deleted on Archidekt."


def signed_in_only(public_url: str = "") -> str:
    return "Archidekt shows this part of the forum to signed-in readers only. " + refusals.not_linked(
        public_url
    )


async def _anonymous(decks: DeckService, sub: str, fn: Any) -> Any:
    async with decks.archidekt_slot(sub):
        try:
            return await fn()
        except ArchidektError as exc:
            if exc.kind == "auth":
                raise DeckError("not_linked", signed_in_only(decks.settings.public_url)) from exc
            raise DeckError(exc.kind, str(exc), retry_after=archidekt_wait(exc)) from exc


async def _page(
    decks: DeckService, sub: str, path: str, params: dict[str, Any] | None = None
) -> dict[str, Any]:
    try:
        if linked(decks, sub):
            return await decks._call(sub, lambda _token, *_: decks.client.site_page_data(path, params))
        return await _anonymous(decks, sub, lambda: decks.client.site_page_data(path, params))
    except DeckError as exc:
        if exc.kind == "changed":
            raise DeckError("unavailable", FORUM_CHANGED) from exc
        raise


def _text(value: Any, limit: int = 300) -> str:
    return clean_text(str(value or ""))[:limit]


def _int(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


async def sections(decks: DeckService, sub: str) -> dict[str, Any]:
    props = await _page(decks, sub, "/forum")
    forums = props.get("forums")
    groups = forums.get("results") if isinstance(forums, dict) else None
    if not isinstance(groups, list):
        raise DeckError("unavailable", FORUM_CHANGED)
    out = []
    for g in groups:
        if not isinstance(g, dict):
            continue
        kids = g.get("children") if isinstance(g.get("children"), list) else []
        out.append(
            {
                "group": _text(g.get("title"), 100),
                "sections": [
                    {
                        "section": _text(k.get("title"), 100),
                        "description": _text(k.get("description")),
                        "posts": _int(k.get("posts")),
                    }
                    for k in kids
                    if isinstance(k, dict) and _text(k.get("title"), 100)
                ],
            }
        )
    groups_out = [g for g in out if g["group"]]
    _remember_listing(groups_out)
    return {"groups": groups_out}


IN_SECTION_MAX = 5000
_IN_SECTION: dict[int, tuple[str, str]] = {}
_LISTED: dict[tuple[str, str], tuple[str, str]] = {}


def _remember_listing(groups: list[dict[str, Any]]) -> None:
    pairs: dict[tuple[str, str], tuple[str, str]] = {}
    for g in groups:
        for k in g["sections"]:
            if len(pairs) < IN_SECTION_MAX:
                pairs[(g["group"].casefold(), k["section"].casefold())] = (g["group"], k["section"])
    _LISTED.clear()
    _LISTED.update(pairs)


def listed_as(group: str, section: str) -> tuple[str, str] | None:
    return _LISTED.get((group.casefold(), section.casefold()))


async def _listed_now(decks: DeckService, sub: str, group: str, section: str) -> tuple[str, str] | None:
    if not _LISTED:
        with contextlib.suppress(DeckError):
            await sections(decks, sub)
    return listed_as(group, section)


def in_section(thread_id: int) -> tuple[str, str] | None:
    return _IN_SECTION.get(thread_id)


def _remember_section(thread_id: int, group: str, section: str) -> None:
    _IN_SECTION.pop(thread_id, None)
    _IN_SECTION[thread_id] = (group, section)
    while len(_IN_SECTION) > IN_SECTION_MAX:
        del _IN_SECTION[next(iter(_IN_SECTION))]


async def threads(
    decks: DeckService,
    sub: str,
    group: str,
    section: str,
    *,
    page: int = 1,
    order: str = "recent",
    search: str = "",
) -> dict[str, Any]:
    group, section = _text(group, 100), _text(section, 100)
    if not group or not section or not group.strip(".") or not section.strip("."):
        raise DeckError("invalid", "Name the forum group and section (get_forum lists them).")
    if order not in ORDERS:
        raise DeckError("invalid", f"order must be one of: {', '.join(ORDERS)}.")
    page = max(1, min(int(page or 1), MAX_PAGE))
    params: dict[str, Any] = {"page": page, "orderBy": ORDERS[order]}
    if search.strip():
        params["q"] = _text(search, 100)
    props = await _page(decks, sub, f"/forum/{quote(group, safe='')}/{quote(section, safe='')}", params)
    body = props.get("threads")
    rows = body.get("results") if isinstance(body, dict) else None
    if not isinstance(rows, list):
        raise DeckError("unavailable", FORUM_CHANGED)
    count = _int(body.get("count"))
    known = await _listed_now(decks, sub, group, section) if rows else None
    out = []
    for t in rows:
        if not isinstance(t, dict) or not _int(t.get("id")):
            continue
        owner = t.get("owner") if isinstance(t.get("owner"), dict) else {}
        recent = t.get("recentPost") if isinstance(t.get("recentPost"), dict) else {}
        by = recent.get("owner") if isinstance(recent.get("owner"), dict) else {}
        if known:
            _remember_section(_int(t.get("id")), *known)
        out.append(
            {
                "id": _int(t.get("id")),
                "title": _text(t.get("title"), 200),
                "type": THREAD_TYPES.get(_int(t.get("type")), ""),
                "archived": t.get("archived") is True,
                "owner": _text(owner.get("username"), 150),
                "responses": _int(t.get("childrenCount")),
                "points": _int(t.get("points")),
                "last_post": {"by": _text(by.get("username"), 150), "at": _text(recent.get("createdAt"), 40)},
            }
        )
    return {
        "group": group,
        "section": section,
        "order": order,
        "search": params.get("q", ""),
        "page": page,
        "pages": max(1, math.ceil(count / THREADS_PER_PAGE)),
        "count": count,
        "threads": out,
    }


async def thread(decks: DeckService, sub: str, thread_id: Any, *, page: int = 1) -> dict[str, Any]:
    from .social import comment_out, rich_text

    tid = _thread_id(thread_id)
    page = max(1, min(int(page or 1), MAX_PAGE))
    try:
        if linked(decks, sub):
            body = await decks._call(
                sub, lambda token, *_: decks.client.comment_thread(token, tid, page=page)
            )
        else:
            body = await _anonymous(decks, sub, lambda: decks.client.comment_thread(None, tid, page=page))
    except DeckError as exc:
        if exc.kind == "not_found":
            raise DeckError("not_found", THREAD_NOT_FOUND) from exc
        raise
    kids = body.get("children")
    results = kids.get("results") if isinstance(kids, dict) else kids if isinstance(kids, list) else []
    links = kids.get("links") if isinstance(kids, dict) else {}
    owner = body.get("owner") if isinstance(body.get("owner"), dict) else {}
    return {
        "id": tid,
        "title": _text(body.get("title"), 200),
        "text": rich_text(body.get("text")),
        "owner": _text(owner.get("username"), 150),
        "created_at": _text(body.get("createdAt"), 40),
        "points": _int(body.get("points")),
        "locked": body.get("locked") is True,
        "archived": body.get("archived") is True,
        "type": THREAD_TYPES.get(_int(body.get("type")), ""),
        "reply_count": _int(body.get("childrenCount")),
        "in": in_section(tid),
        "page": page,
        "has_more": bool(isinstance(links, dict) and links.get("next")),
        "replies": [comment_out(c) for c in results if isinstance(c, dict)],
        "url": f"https://archidekt.com/forum/thread/{tid}",
    }
