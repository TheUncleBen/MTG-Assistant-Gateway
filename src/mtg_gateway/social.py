from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from . import formatting, prefs, refusals
from .archidekt import VOTE_DOWN, VOTE_NONE, VOTE_UP, ArchidektError, Deck, QuillDoc, plain_text, rich_text
from .decklist import clean_text
from .decks import DeckError, _clean_deck_id, settled
from .digits import is_digits
from .pages import NO_STORE, browser_session, csrf_header_ok, read_limited
from .saves import NOT_KNOWN, Answers

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer

    from .app import AppState

MAX_COMMENT = 2000
MAX_THREAD_DEPTH = 6
FOLLOWING_PAGES = 5
FOLLOWING_LOOKUP_PAGES = 20
FOLLOWING_TTL = 120.0
_STATUS = {
    "csrf": 403,
    "invalid": 400,
    "not_found": 404,
    "not_linked": 409,
    "auth": 409,
    "forbidden": 403,
    "unavailable": 503,
    "rate_limited": 503,
    "busy": 429,
    "contract": 502,
    "writes_disabled": 403,
    "verify_mismatch": 502,
    "stale": 409,
    "accepted": 409,
}
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


MAX_PAGE = 1000
ROOT_TTL = 600.0
ROOT_MAX = 2000
NOT_IN_THREAD = "That comment is not in this deck's thread, or no longer on the page it was shown on."
POST_IN_DOUBT = (
    "No answer came back, so it is not known whether your text was posted. "
    "Reload the page to see before you post it again."
)


def comment_text(text: str) -> str:
    text = str(text)
    while True:
        clean = _CONTROL.sub("", plain_text(text).replace("\r\n", "\n")).strip()
        if clean == text:
            return clean
        text = clean


class PostInDoubt(DeckError):
    pass


def _fail(kind: str, message: str) -> JSONResponse:
    return JSONResponse(
        {"ok": False, "error": kind, "message": message}, _STATUS.get(kind, 400), headers=NO_STORE
    )


def _err(exc: Exception) -> JSONResponse:
    if isinstance(exc, (DeckError, ArchidektError)):
        kind = exc.kind
        msg = str(exc)
        if kind == "auth":
            msg = "Archidekt did not accept your linked session; relink it on the Account page."
        if kind == "contract":
            msg = "Archidekt answered in an unexpected way; try again."
        return _fail(kind, msg)
    raise exc


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def comment_out(c: dict[str, Any], depth: int = 0, *, keep_doc: bool = False) -> dict[str, Any]:
    owner = c.get("owner") if isinstance(c.get("owner"), dict) else {}
    kids = c.get("children")
    results = kids.get("results") if isinstance(kids, dict) else kids if isinstance(kids, list) else []
    doc = {"_doc": c["text"]} if keep_doc and formatting.is_formatted(c.get("text")) else {}
    return {
        **doc,
        "id": _int(c.get("id")),
        "text": rich_text(c.get("text")),
        "owner": {
            "id": _int(owner.get("id")),
            "username": str(owner.get("username") or ""),
        },
        "created_at": str(c.get("createdAt") or ""),
        "edited_at": str(c.get("editedAt") or "") or None,
        "points": _int(c.get("points")) or 0,
        "user_vote": _int(c.get("userInput")) or 0,
        "archived": c.get("archived") is True,
        "replies": [comment_out(k, depth + 1, keep_doc=keep_doc) for k in results if isinstance(k, dict)]
        if depth < MAX_THREAD_DEPTH
        else [],
        "reply_count": _int(c.get("childrenCount")) or 0,
    }


def _find(comments: list[dict[str, Any]], comment_id: int) -> dict[str, Any] | None:
    for c in comments:
        if c.get("id") == comment_id:
            return c
        hit = _find(c.get("replies") or [], comment_id)
        if hit is not None:
            return hit
    return None


def _ids(comments: list[dict[str, Any]]) -> set[int]:
    out: set[int] = set()
    for c in comments:
        if c.get("id") is not None:
            out.add(int(c["id"]))
        out |= _ids(c.get("replies") or [])
    return out


class SocialService:
    def __init__(self, state: AppState):
        self.state = state
        self.decks = state.decks
        self.client = state.decks.client
        self._following: dict[str, tuple[float, dict[int, str]]] = {}
        self._following_next: dict[str, int | None] = {}
        self._following_upto: dict[str, int] = {}
        self._following_locks: dict[str, asyncio.Lock] = {}
        self._following_gen: dict[str, int] = {}
        self._roots: dict[tuple[str, str], tuple[float, int | None]] = {}

    def _me(self, sub: str) -> tuple[str, str]:
        link = self.state.db.get_link(sub)
        if link is None:
            raise DeckError("not_linked", refusals.not_linked(self.state.settings.public_url))
        uid = str(link.get("archidekt_user_id") or "")
        if not is_digits(uid):
            raise DeckError("not_linked", refusals.no_user_id(self.state.settings.public_url))
        return uid, str(link.get("archidekt_username") or "")

    async def deck(self, sub: str, deck_id: str) -> Deck:
        return await self.decks.get_any_deck(sub, deck_id)

    async def vote(self, sub: str, deck_id: str, want: int) -> dict[str, Any]:
        self.decks._writes_switch()
        self._me(sub)
        deck = await self.deck(sub, deck_id)
        if deck.user_vote == want:
            return {"vote": want, "points": deck.points}
        if want == VOTE_NONE:
            await self.decks._call(
                sub,
                lambda t: self.client.vote_deck(t, deck.id, up=deck.user_vote != VOTE_DOWN, remove=True),
            )
        else:
            await self.decks._call(sub, lambda t: self.client.vote_deck(t, deck.id, up=want == VOTE_UP))
        weight = {VOTE_UP: 1, VOTE_DOWN: -1, VOTE_NONE: 0}
        points = deck.points - weight[deck.user_vote] + weight[want]
        self.state.db.audit("deck_voted", sub=sub, detail={"deck_id": deck.id, "vote": want})
        return {"vote": want, "points": points}

    async def vote_comment(
        self, sub: str, deck_id: str, comment_id: int, want: int, page: int = 1
    ) -> dict[str, Any]:
        self.decks._writes_switch()
        uid, _name = self._me(sub)
        found, _thread = await self.find_comment(sub, deck_id, comment_id, page)
        if str(found["owner"]["id"]) == uid:
            raise DeckError("invalid", refusals.OWN_COMMENT_VOTE)
        if found["archived"]:
            raise DeckError("invalid", refusals.ARCHIVED_COMMENT)
        if found["user_vote"] == want:
            return {"comment": comment_id, "vote": want, "points": found["points"]}
        if want == VOTE_NONE:
            up = found["user_vote"] != VOTE_DOWN
            await self.decks._call(sub, lambda t: self.client.vote_comment(t, comment_id, up=up, remove=True))
        else:
            await self.decks._call(sub, lambda t: self.client.vote_comment(t, comment_id, up=want == VOTE_UP))
        weight = {VOTE_UP: 1, VOTE_DOWN: -1, VOTE_NONE: 0}
        before = found["user_vote"] if found["user_vote"] in weight else VOTE_NONE
        points = found["points"] - weight[before] + weight[want]
        self.state.db.audit(
            "comment_voted", sub=sub, detail={"deck_id": deck_id, "comment": comment_id, "vote": want}
        )
        return {"comment": comment_id, "vote": want, "points": points}

    async def bookmark(self, sub: str, deck_id: str, on: bool) -> dict[str, Any]:
        self.decks._writes_switch()
        self._me(sub)
        await self.decks._call(sub, lambda t: self.client.bookmark_deck(t, deck_id, on=on))
        self.state.db.audit("deck_bookmarked", sub=sub, detail={"deck_id": deck_id, "on": on})
        return {"bookmarked": on}

    async def following(self, sub: str) -> set[int]:
        return set(await self.following_names(sub))

    async def following_names(self, sub: str) -> dict[int, str]:
        remembered = self._remembered(sub)
        users = await self._read_following(sub, pages=FOLLOWING_PAGES)
        if not users and remembered:
            self._forget_following(sub)
            users = await self._read_following(sub, pages=FOLLOWING_PAGES)
        return users

    def _remembered(self, sub: str) -> bool:
        held = self._following.get(sub)
        return bool(held and held[0] > time.monotonic())

    def _forget_following(self, sub: str) -> None:
        self._following_gen[sub] = self._following_gen.get(sub, 0) + 1
        self._following.pop(sub, None)
        self._following_next.pop(sub, None)
        self._following_upto.pop(sub, None)

    async def find_followed(self, sub: str, username: str) -> tuple[int, str] | None:
        want = username.casefold()

        def hit(users: dict[int, str]) -> tuple[int, str] | None:
            return next(((i, n) for i, n in users.items() if n.casefold() == want), None)

        def read() -> Awaitable[dict[int, str]]:
            return self._read_following(sub, pages=FOLLOWING_LOOKUP_PAGES, until=lambda u: hit(u) is not None)

        remembered = self._remembered(sub)
        found = hit(await read())
        if (
            found is None
            and remembered
            and not self.following_cut(sub)
            and self._following_upto.get(sub, FOLLOWING_LOOKUP_PAGES) <= FOLLOWING_PAGES
        ):
            self._forget_following(sub)
            found = hit(await read())
        return found

    def following_cut(self, sub: str) -> bool:
        return self._following_next.get(sub) is not None

    async def _read_following(
        self,
        sub: str,
        *,
        pages: int,
        until: Callable[[dict[int, str]], bool] | None = None,
    ) -> dict[int, str]:
        uid, _name = self._me(sub)
        lock = self._following_locks.setdefault(sub, asyncio.Lock())
        mine: tuple[int, float, dict[int, str], int | None] | None = None
        while True:
            async with lock:
                gen = self._following_gen.get(sub, 0)
                hit = self._following.get(sub)
                now = time.monotonic()
                if hit and hit[0] > now:
                    expires, users, page = hit[0], dict(hit[1]), self._following_next.get(sub)
                elif mine is not None and mine[0] == gen:
                    expires, users, page = mine[1], dict(mine[2]), mine[3]
                else:
                    expires, users, page = now + FOLLOWING_TTL, {}, 1
                if page is None or page > pages or (until and until(users)):
                    return users
                asked = page
                try:
                    body = await self.decks._call(
                        sub, lambda t, page=page: self.client.following(t, uid, page)
                    )
                    for row in body["results"]:
                        if isinstance(row, dict) and _int(row.get("id")) is not None:
                            users[int(row["id"])] = str(row.get("username") or "")
                    page = page + 1 if body.get("next") else None
                    mine = (gen, expires, users, page)
                finally:
                    if self._following_gen.get(sub, 0) == gen:
                        self._following[sub] = (expires, users)
                        self._following_next[sub] = page
                        self._following_upto[sub] = asked

    async def collaborators(self, sub: str, deck_id: str, *, owned: bool = False) -> list[dict[str, Any]]:
        self._me(sub)
        if not owned:
            deck_id = (await self.decks.get_own_deck(sub, deck_id)).id
        rows = await self.decks._call(sub, lambda t: self.client.deck_editors(t, str(deck_id)))
        out = []
        for r in rows:
            user = r.get("user") if isinstance(r.get("user"), dict) else {}
            by = r.get("createdBy") if isinstance(r.get("createdBy"), dict) else {}
            if _int(r.get("id")) is None or _int(user.get("id")) is None:
                continue
            out.append(
                {
                    "editor_id": int(r["id"]),
                    "user_id": int(user["id"]),
                    "username": clean_text(str(user.get("username") or "")),
                    "added_by": clean_text(str(by.get("username") or "")),
                    "added_at": str(r.get("createdAt") or ""),
                }
            )
        return out

    async def _shares_with(self, sub: str, deck_id: str, user_id: int, *, want: bool) -> bool:
        async def shared() -> bool:
            return any(c["user_id"] == user_id for c in await self.collaborators(sub, deck_id, owned=True))

        return await settled(shared, lambda now: now != want)

    async def add_collaborator(self, sub: str, deck_id: str, user_id: int) -> dict[str, Any]:
        self.decks._writes_switch()
        uid, _name = self._me(sub)
        if str(user_id) == uid:
            raise DeckError("invalid", "You own this deck already.")
        if any(c["user_id"] == user_id for c in await self.collaborators(sub, deck_id)):
            return {"added": False, "already": True, "verified": True}
        await self.decks._call(sub, lambda t: self.client.add_deck_editor(t, deck_id, user_id))
        self.state.db.audit("collaborator_added", sub=sub, detail={"deck_id": deck_id, "user_id": user_id})
        if not await self._shares_with(sub, deck_id, user_id, want=True):
            raise DeckError(
                "verify_mismatch", "Archidekt accepted the request but the deck does not list them."
            )
        return {"added": True, "verified": True}

    async def remove_collaborator(self, sub: str, deck_id: str, user_id: int) -> dict[str, Any]:
        self.decks._writes_switch()
        row = next((c for c in await self.collaborators(sub, deck_id) if c["user_id"] == user_id), None)
        if row is None:
            return {"removed": False, "already": True, "verified": True}
        await self.decks._call(sub, lambda t: self.client.remove_deck_editor(t, row["editor_id"]))
        self.state.db.audit("collaborator_removed", sub=sub, detail={"deck_id": deck_id, "user_id": user_id})
        if await self._shares_with(sub, deck_id, user_id, want=False):
            raise DeckError(
                "verify_mismatch", "Archidekt accepted the request but the deck still lists them."
            )
        return {"removed": True, "verified": True}

    async def follow_state(self, sub: str, user_id: int, *, lookup: bool = False) -> dict[str, Any]:
        uid, _name = self._me(sub)
        if str(user_id) == uid:
            return {"self": True, "following": False}
        users = await self._read_following(
            sub, pages=FOLLOWING_LOOKUP_PAGES if lookup else FOLLOWING_PAGES, until=lambda u: user_id in u
        )
        following = user_id in users
        if not following and self.following_cut(sub):
            return {"self": False, "following": False, "unknown": True}
        return {"self": False, "following": following}

    async def follow(self, sub: str, user_id: int, on: bool) -> dict[str, Any]:
        self.decks._writes_switch()
        uid, _name = self._me(sub)
        if str(user_id) == uid:
            raise DeckError("invalid", refusals.FOLLOW_SELF)
        await self.decks._call(sub, lambda t: self.client.follow_user(t, user_id, on=on))
        self._forget_following(sub)
        self.state.db.audit("user_followed", sub=sub, detail={"user_id": user_id, "on": on})
        return {"following": on}

    def note_root(self, sub: str, deck: Deck) -> None:
        if len(self._roots) >= ROOT_MAX:
            self._roots.clear()
        self._roots[(sub, str(deck.id))] = (time.monotonic(), deck.comment_root)

    async def _root(self, sub: str, deck_id: str, *, reuse: bool) -> int | None:
        from .forum import thread_of

        forum_thread = thread_of(deck_id)
        if forum_thread is not None:
            return forum_thread
        key = (sub, str(deck_id))
        hit = self._roots.get(key)
        if reuse and hit is not None and time.monotonic() - hit[0] < ROOT_TTL:
            return hit[1]
        deck = await self.deck(sub, deck_id)
        self.note_root(sub, deck)
        return deck.comment_root

    async def comments(
        self, sub: str, deck_id: str, page: int = 1, *, keep_doc: bool = False, reuse_root: bool = False
    ) -> dict[str, Any]:
        page = max(1, min(int(page), MAX_PAGE))
        root = await self._root(sub, deck_id, reuse=reuse_root and self.state.db.get_link(sub) is not None)
        if root is None:
            return {"root": None, "count": 0, "comments": [], "page": 1, "has_more": False}
        linked = self.state.db.get_link(sub) is not None
        if linked:
            body = await self.decks._call(sub, lambda t: self.client.comment_thread(t, root, page=page))
        else:
            async with self.decks.archidekt_slot(sub):
                body = await self.client.comment_thread(None, root, page=page)
        kids = body.get("children")
        results = kids.get("results") if isinstance(kids, dict) else kids if isinstance(kids, list) else []
        links = kids.get("links") if isinstance(kids, dict) else {}
        count = kids.get("count") if isinstance(kids, dict) else None
        comments = [comment_out(c, keep_doc=keep_doc) for c in results if isinstance(c, dict)]
        link = self.state.db.get_link(sub) if linked else None
        raw_me = str((link or {}).get("archidekt_user_id") or "")
        me = int(raw_me) if is_digits(raw_me) else None
        return {
            "root": root,
            "count": count if isinstance(count, int) else len(comments),
            "comments": comments,
            "page": page,
            "has_more": bool(isinstance(links, dict) and links.get("next")),
            "me": me,
        }

    async def find_comment(
        self, sub: str, deck_id: str, comment_id: int, page: int = 1, *, keep_doc: bool = False
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        thread = await self.comments(sub, deck_id, page, keep_doc=keep_doc, reuse_root=True)
        found = _find(thread["comments"], comment_id)
        near = [thread["page"] - 1, thread["page"] + 1]
        if thread["has_more"] and thread["comments"]:
            near.append(-(-int(thread["count"]) // len(thread["comments"])))
        seen = {thread["page"]}
        for other_page in near:
            if found is not None or other_page < 1 or other_page in seen:
                continue
            if other_page > thread["page"] and not thread["has_more"]:
                continue
            seen.add(other_page)
            other = await self.comments(sub, deck_id, other_page, keep_doc=keep_doc, reuse_root=True)
            found = _find(other["comments"], comment_id)
            if found is not None:
                thread = other
        if found is None:
            raise DeckError("not_found", NOT_IN_THREAD)
        return found, thread

    def _own_comment(self, sub: str, found: dict[str, Any]) -> dict[str, Any]:
        uid, _name = self._me(sub)
        if str(found["owner"]["id"]) != uid:
            raise DeckError("forbidden", refusals.NOT_OWN_COMMENT)
        return found

    async def edit_comment(
        self,
        sub: str,
        deck_id: str,
        comment_id: int,
        text: str,
        *,
        expect_doc: str | None = None,
        page: int = 1,
    ) -> dict[str, Any]:
        self.decks._writes_switch()
        text = comment_text(text)
        if not text:
            raise DeckError("invalid", refusals.EMPTY_COMMENT)
        if len(text) > MAX_COMMENT:
            raise DeckError("invalid", refusals.comment_too_long(MAX_COMMENT))
        found, thread = await self.find_comment(sub, deck_id, comment_id, page, keep_doc=True)
        self._own_comment(sub, found)
        kept = formatting.keep_formatting(found.get("_doc"), text)
        if expect_doc is not None and (kept[0] if kept else "") != expect_doc:
            raise DeckError(
                "stale",
                "This comment changed on Archidekt since the change was reviewed, so it would not "
                "look as reviewed. Nothing was sent to Archidekt.",
            )
        write: str = QuillDoc(kept[0]) if kept else text
        await self.decks._call(sub, lambda t: self.client.comment_update(t, comment_id, write))

        async def comment_now() -> dict[str, Any] | None:
            now = await self.comments(sub, deck_id, thread["page"], reuse_root=True)
            return _find(now["comments"], comment_id)

        def shows(seen: dict[str, Any] | None) -> bool:
            return seen is not None and seen["text"] == text

        after = await settled(comment_now, lambda seen: not shows(seen))
        ok = shows(after)
        self.state.db.audit(
            "deck_comment_edited", sub=sub, detail={"deck_id": deck_id, "comment": comment_id, "verified": ok}
        )
        if not ok:
            raise DeckError(
                "verify_mismatch", "Archidekt accepted the edit but the thread does not show it yet."
            )
        return {"comment": after}

    async def delete_comment(self, sub: str, deck_id: str, comment_id: int, page: int = 1) -> dict[str, Any]:
        self.decks._writes_switch()
        found, thread = await self.find_comment(sub, deck_id, comment_id, page)
        self._own_comment(sub, found)
        await self.decks._call(sub, lambda t: self.client.comment_delete(t, comment_id))
        after = await settled(
            lambda: self.comments(sub, deck_id, thread["page"], reuse_root=True),
            lambda now: _find(now["comments"], comment_id) is not None,
        )
        gone = _find(after["comments"], comment_id) is None
        self.state.db.audit(
            "deck_comment_deleted",
            sub=sub,
            detail={"deck_id": deck_id, "comment": comment_id, "verified": gone},
        )
        if not gone:
            raise DeckError(
                "verify_mismatch", "Archidekt accepted the request but the comment is still there."
            )
        return {"deleted": comment_id, "count": after["count"]}

    async def comment(
        self, sub: str, deck_id: str, text: str, parent: int | None, page: int = 1, *, marks: bool = False
    ) -> dict[str, Any]:
        self.decks._writes_switch()
        _uid, name = self._me(sub)
        text = comment_text(text)
        if marks and formatting.has_marks(text):
            doc = formatting.marks_doc(text)
            words = formatting.marks_text(text)
            if doc is not None and comment_text(words) == words.strip():
                text = QuillDoc(doc)
            else:
                text = words
        if not text:
            raise DeckError("invalid", refusals.EMPTY_COMMENT)
        if len(rich_text(text) if isinstance(text, QuillDoc) else text) > MAX_COMMENT:
            raise DeckError("invalid", refusals.comment_too_long(MAX_COMMENT))
        if parent is None:
            root = await self._root(sub, deck_id, reuse=True)
            if root is None:
                raise DeckError("unavailable", "Archidekt reports no thread for this deck.")
            target = root
        else:
            try:
                await self.find_comment(sub, deck_id, parent, page)
            except DeckError as exc:
                if exc.kind != "not_found":
                    raise
                raise DeckError("invalid", NOT_IN_THREAD) from exc
            target = parent
        try:
            created = await self.decks._call(sub, lambda t: self.client.comment_create(t, target, text))
        except DeckError as exc:
            turned_down = exc.http_status is not None and 300 <= exc.http_status < 500
            if exc.kind in ("unavailable", "contract") and exc.sent and not turned_down:
                raise PostInDoubt(exc.kind, str(exc), retry_after=exc.retry_after, **exc.extra) from exc
            raise
        self.state.db.audit("deck_commented", sub=sub, detail={"deck_id": deck_id, "parent": target})
        out = comment_out(created)
        if not out["owner"]["username"]:
            out["owner"]["username"] = name
        if out["owner"].get("id") is None and is_digits(_uid):
            out["owner"]["id"] = int(_uid)
        return {"comment": out, "parent": target}


def add_social_routes(server: MCPServer, state: AppState) -> SocialService:
    s = state.settings
    service = SocialService(state)
    state.social = service
    state.decks.social = service
    answers = Answers()

    def who(request: Request, *, write: bool) -> str | Response:
        sub, sid = browser_session(state, request)
        if not sub or not sid:
            return JSONResponse(
                {"ok": False, "error": "unauthenticated", "login": "/login"}, 401, headers=NO_STORE
            )
        if write:
            if not csrf_header_ok(s, sid, request):
                return _fail("csrf", "Reload the page and try again.")
        elif not prefs.from_this_site(request):
            return JSONResponse({"ok": False, "error": "cross_site"}, 403, headers=NO_STORE)
        return sub

    async def body(request: Request) -> dict[str, Any] | Response:
        raw = await read_limited(request, 64_000)
        if raw is None:
            return _fail("invalid", "request too large")
        try:
            data = json.loads(raw or b"{}")
        except (ValueError, RecursionError):
            return _fail("invalid", "bad JSON")
        return data if isinstance(data, dict) else _fail("invalid", "expected an object")

    def deck_id(request: Request) -> str:
        from .forum import thread_of

        raw = request.path_params["deck_id"]
        return raw if thread_of(raw) is not None else _clean_deck_id(raw)

    def user_id(request: Request) -> int:
        raw = str(request.path_params["user_id"])
        if not is_digits(raw) or len(raw) > 12:
            raise DeckError("invalid", "User ID is not a number.")
        return int(raw)

    @server.custom_route("/social/api/decks/{deck_id}/vote", methods=["POST"], include_in_schema=False)
    async def vote(request: Request) -> Response:
        sub = who(request, write=True)
        if isinstance(sub, Response):
            return sub
        data = await body(request)
        if isinstance(data, Response):
            return data
        want = {"up": VOTE_UP, "down": VOTE_DOWN, "none": VOTE_NONE}.get(str(data.get("vote")))
        if want is None:
            return _fail("invalid", "vote must be up, down or none")
        try:
            out = await service.vote(sub, deck_id(request), want)
        except (DeckError, ArchidektError) as exc:
            return _err(exc)
        return JSONResponse({"ok": True, **out}, headers=NO_STORE)

    @server.custom_route("/social/api/decks/{deck_id}/bookmark", methods=["POST"], include_in_schema=False)
    async def bookmark(request: Request) -> Response:
        sub = who(request, write=True)
        if isinstance(sub, Response):
            return sub
        data = await body(request)
        if isinstance(data, Response):
            return data
        if not isinstance(data.get("on"), bool):
            return _fail("invalid", "on must be true or false")
        try:
            out = await service.bookmark(sub, deck_id(request), data["on"])
        except (DeckError, ArchidektError) as exc:
            return _err(exc)
        return JSONResponse({"ok": True, **out}, headers=NO_STORE)

    @server.custom_route("/social/api/users/{user_id}/follow", methods=["GET"], include_in_schema=False)
    async def follow_state(request: Request) -> Response:
        sub = who(request, write=False)
        if isinstance(sub, Response):
            return sub
        try:
            out = await service.follow_state(sub, user_id(request))
        except (DeckError, ArchidektError) as exc:
            return _err(exc)
        return JSONResponse({"ok": True, **out}, headers=NO_STORE)

    @server.custom_route("/social/api/users/{user_id}/follow", methods=["POST"], include_in_schema=False)
    async def follow(request: Request) -> Response:
        sub = who(request, write=True)
        if isinstance(sub, Response):
            return sub
        data = await body(request)
        if isinstance(data, Response):
            return data
        if not isinstance(data.get("on"), bool):
            return _fail("invalid", "on must be true or false")
        try:
            out = await service.follow(sub, user_id(request), data["on"])
        except (DeckError, ArchidektError) as exc:
            return _err(exc)
        return JSONResponse({"ok": True, **out}, headers=NO_STORE)

    @server.custom_route("/social/api/decks/{deck_id}/comments", methods=["GET"], include_in_schema=False)
    async def comments(request: Request) -> Response:
        sub = who(request, write=False)
        if isinstance(sub, Response):
            return sub
        try:
            page = max(1, min(int(request.query_params.get("page") or 1), 1000))
        except ValueError:
            page = 1
        try:
            out = await service.comments(sub, deck_id(request), page)
        except (DeckError, ArchidektError) as exc:
            return _err(exc)
        return JSONResponse({"ok": True, **out}, headers=NO_STORE)

    @server.custom_route("/social/api/decks/{deck_id}/comments", methods=["POST"], include_in_schema=False)
    async def comment(request: Request) -> Response:
        sub = who(request, write=True)
        if isinstance(sub, Response):
            return sub
        made = await answers.once(sub, request, lambda: post_comment(request, sub))
        doubt = made.status_code == 409 and json.loads(made.body).get("message") == NOT_KNOWN
        return _fail("accepted", POST_IN_DOUBT) if doubt else made

    async def post_comment(request: Request, sub: str) -> Response:
        data = await body(request)
        if isinstance(data, Response):
            return data
        parent = data.get("parent")
        if parent is not None and _int(parent) is None:
            return _fail("invalid", "parent must be a comment ID")
        if not isinstance(data.get("text"), str):
            return _fail("invalid", "text must be a string")
        try:
            out = await service.comment(
                sub,
                deck_id(request),
                data["text"],
                parent,
                page_of(request, data),
                marks=data.get("marks") is True,
            )
        except PostInDoubt:
            return _fail("accepted", POST_IN_DOUBT)
        except (DeckError, ArchidektError) as exc:
            return _err(exc)
        return JSONResponse({"ok": True, **out}, status_code=201, headers=NO_STORE)

    def page_of(request: Request, data: dict[str, Any] | None = None) -> int:
        raw = (data or {}).get("page", request.query_params.get("page"))
        try:
            return max(1, min(int(raw or 1), MAX_PAGE))
        except (TypeError, ValueError):
            return 1

    def comment_id(request: Request) -> int | None:
        raw = str(request.path_params.get("comment_id") or "")
        return int(raw) if is_digits(raw) and len(raw) <= 12 else None

    @server.custom_route(
        "/social/api/decks/{deck_id}/comments/{comment_id}", methods=["PATCH"], include_in_schema=False
    )
    async def edit_comment(request: Request) -> Response:
        sub = who(request, write=True)
        if isinstance(sub, Response):
            return sub
        cid = comment_id(request)
        if cid is None:
            return _fail("invalid", "comment ID must be a number")
        data = await body(request)
        if isinstance(data, Response):
            return data
        if not isinstance(data.get("text"), str):
            return _fail("invalid", "text must be a string")
        try:
            out = await service.edit_comment(
                sub, deck_id(request), cid, data["text"], page=page_of(request, data)
            )
        except (DeckError, ArchidektError) as exc:
            return _err(exc)
        return JSONResponse({"ok": True, **out}, headers=NO_STORE)

    @server.custom_route(
        "/social/api/decks/{deck_id}/comments/{comment_id}/vote", methods=["POST"], include_in_schema=False
    )
    async def vote_comment(request: Request) -> Response:
        sub = who(request, write=True)
        if isinstance(sub, Response):
            return sub
        cid = comment_id(request)
        if cid is None:
            return _fail("invalid", "comment ID must be a number")
        data = await body(request)
        if isinstance(data, Response):
            return data
        want = {"up": VOTE_UP, "down": VOTE_DOWN, "none": VOTE_NONE}.get(str(data.get("vote")))
        if want is None:
            return _fail("invalid", "vote must be up, down or none")
        try:
            out = await service.vote_comment(sub, deck_id(request), cid, want, page_of(request, data))
        except (DeckError, ArchidektError) as exc:
            return _err(exc)
        return JSONResponse({"ok": True, **out}, headers=NO_STORE)

    @server.custom_route(
        "/social/api/decks/{deck_id}/comments/{comment_id}", methods=["DELETE"], include_in_schema=False
    )
    async def delete_comment(request: Request) -> Response:
        sub = who(request, write=True)
        if isinstance(sub, Response):
            return sub
        cid = comment_id(request)
        if cid is None:
            return _fail("invalid", "comment ID must be a number")
        try:
            out = await service.delete_comment(sub, deck_id(request), cid, page_of(request))
        except (DeckError, ArchidektError) as exc:
            return _err(exc)
        return JSONResponse({"ok": True, **out}, headers=NO_STORE)

    return service
