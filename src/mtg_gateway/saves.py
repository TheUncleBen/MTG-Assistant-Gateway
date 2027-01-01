from __future__ import annotations

import asyncio
import contextlib
import functools
import hashlib
import json
import secrets
import time
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from .decks import DeckError, may_have_changed
from .digits import is_digits
from .pages import read_limited

if TYPE_CHECKING:
    from .decks import DeckService

HEADER = "X-Save-Id"
SENT_AGO = "X-Save-Sent-Ago"
ANSWERED = "X-MTG-Answered"
MAX_ID = 64
KEEP = 200
KEEP_ANSWERS = 50
BINDER_ADD = "/collection/api/add"
MAX_RUNNING_ADDS = 3
STILL_ADDING = "Your other cards are still being added, so this one was not. Try again when they are in."
MAX_ANSWERED_BODY = 2_000_000
GIVEN_UP = "The page stopped waiting for this change, so it was not made. Send it again."
NOT_KNOWN = (
    "The gateway no longer has the answer to this change, so it is not known whether it was made. "
    "Look at your binder before you send it again."
)
SENT_TWICE = "This change was already sent, so it was not made a second time."


@dataclass
class Save:
    running: bool = True
    given_up: bool = False
    proposal_id: str = ""
    question_id: str = ""
    settled: str = ""
    warnings: list[str] = field(default_factory=list)
    rows: dict[str, Any] = field(default_factory=dict)
    at: float = field(default_factory=time.monotonic)


current_save: ContextVar[Save | None] = ContextVar("current_save", default=None)


def applying(proposal_id: str) -> None:
    save = current_save.get()
    if save is not None:
        save.proposal_id = proposal_id


def asking(proposal_id: str) -> None:
    save = current_save.get()
    if save is not None:
        save.question_id = proposal_id


def settled(state: str) -> None:
    save = current_save.get()
    if save is not None:
        save.settled = state


def told_rows(rows: dict[str, Any]) -> None:
    save = current_save.get()
    if save is not None:
        save.rows = rows


def warned(warnings: list[str]) -> None:
    save = current_save.get()
    if save is not None:
        save.warnings = warnings


def is_id(save_id: str) -> bool:
    return 0 < len(save_id) <= MAX_ID and save_id.isascii() and save_id.isalnum()


class Saves:
    def __init__(self, decks: DeckService):
        self.decks = decks
        self.started = time.monotonic()
        self._saves: dict[str, dict[str, Save]] = {}
        self._known_since: dict[str, float] = {}

    def _put(self, sub: str, save_id: str, save: Save) -> None:
        mine = self._saves.setdefault(sub, {})
        mine[save_id] = save
        for old in [k for k, v in mine.items() if not v.running][: max(0, len(mine) - KEEP)]:
            self._known_since[sub] = max(self._known_since.get(sub, self.started), mine.pop(old).at)

    def _get(self, sub: str, save_id: str) -> Save | None:
        return self._saves.get(sub, {}).get(save_id)

    def _outcome(self, sub: str, save: Save) -> str:
        pid = save.proposal_id
        row = (self.decks.db.get_proposal(pid, sub) or {}) if pid else {}
        state = row.get("state")
        if state == "applied":
            return "saved"
        if state == "applying" or save.running or self.decks.is_running(pid):
            return "saving"
        if save.settled:
            return save.settled
        return "part" if may_have_changed(row.get("result") or {}) else "absent"

    def check(self, sub: str, save_id: str) -> dict[str, Any]:
        save = self._get(sub, save_id)
        if save is None:
            save = Save(running=False)
            self._put(sub, save_id, save)
        state = "absent" if save.given_up else self._outcome(sub, save)
        if state == "absent":
            save.given_up = True
            self._drop_question(sub, save)
        since = self._known_since.get(sub, self.started)
        out: dict[str, Any] = {"state": state, "up_seconds": round(time.monotonic() - since, 1)}
        if state == "absent":
            row = (self.decks.db.get_proposal(save.proposal_id, sub) or {}) if save.proposal_id else {}
            result = row.get("result") or {}
            out["unwritten"] = not (result.get("read_back_unchanged") or result.get("deck_written"))
        if state == "saved" and save.warnings:
            out["warnings"] = save.warnings
        if state == "saved":
            if save.proposal_id:
                out["proposal_id"] = save.proposal_id
            out.update(save.rows)
        return out

    def _drop_question(self, sub: str, save: Save) -> None:
        pid, save.question_id = save.question_id, ""
        if not pid:
            return
        with contextlib.suppress(DeckError):
            self.decks.reject(sub, pid, via="browser")

    def numbered(self, handler: Callable[..., Awaitable[Response]]) -> Callable[..., Awaitable[Response]]:
        @functools.wraps(handler)
        async def run(request: Request, who: Any) -> Response:
            save_id = request.headers.get(HEADER, "")
            if not save_id or who.via != "browser":
                return await handler(request, who)
            if not is_id(save_id):
                raise DeckError("invalid", f"{HEADER} must be up to {MAX_ID} letters and digits.")
            before = self._get(who.sub, save_id)
            if before is not None:
                if before.given_up:
                    raise DeckError("changed", GIVEN_UP)
                if self._outcome(who.sub, before) != "absent":
                    raise DeckError("already_applied", SENT_TWICE)
                self._drop_question(who.sub, before)
            save = Save()
            self._put(who.sub, save_id, save)
            token = current_save.set(save)
            try:
                return await handler(request, who)
            finally:
                save.running = False
                current_save.reset(token)

        return run


BOOT = secrets.token_hex(4)
FORM_FIELD = "save_id"


def form_number() -> str:
    return f"<input type='hidden' name='{FORM_FIELD}' value='{BOOT}{secrets.token_hex(8)}'>"


class Forms:
    def __init__(self) -> None:
        self._sent: dict[str, dict[str, asyncio.Future[Response]]] = {}

    async def once(
        self,
        sub: str,
        data: dict[str, str],
        work: Callable[[], Awaitable[Response]],
        made: Callable[[Response], bool],
    ) -> tuple[Response | None, bool]:
        number = data.get(FORM_FIELD, "")
        if not is_id(number):
            return await work(), False
        if not number.startswith(BOOT):
            return None, True
        said = json.dumps(sorted((k, v) for k, v in data.items() if k not in ("csrf", "next")))
        key = number + hashlib.sha256(said.encode()).hexdigest()
        mine = self._sent.setdefault(sub, {})
        if (task := mine.get(key)) is not None:
            return await asyncio.shield(task), True
        task = asyncio.ensure_future(work())
        mine[key] = task
        for old in [k for k, v in mine.items() if v.done()][: max(0, len(mine) - KEEP_ANSWERS)]:
            del mine[old]

        def settled(done: asyncio.Future[Response]) -> None:
            if done.cancelled() or done.exception() is not None or not made(done.result()):
                mine.pop(key, None)

        task.add_done_callback(settled)
        return await asyncio.shield(task), False


def _not_known() -> Response:
    return JSONResponse(
        {"ok": False, "error": "accepted", "message": NOT_KNOWN},
        409,
        headers={"Cache-Control": "no-store", ANSWERED: "1"},
    )


class Answers:
    def __init__(self) -> None:
        self._kept: dict[str, dict[str, asyncio.Task[Response]]] = {}
        self._adds: dict[str, set[asyncio.Task[Response]]] = {}
        self._known_since: dict[str, float] = {}
        self.started = time.monotonic()

    async def once(self, sub: str, request: Request, work: Callable[[], Awaitable[Response]]) -> Response:
        save_id = request.headers.get(HEADER, "")
        if not is_id(save_id):
            return await work()
        body = await read_limited(request, MAX_ANSWERED_BODY)
        if body is None:
            return JSONResponse(
                {"ok": False, "error": "too_large"}, 413, headers={"Cache-Control": "no-store"}
            )
        request._body = body
        mine = self._kept.setdefault(sub, {})
        task = mine.get(save_id)
        if task is not None and task.done() and (task.cancelled() or task.exception() is not None):
            return _not_known()
        again = task is not None
        if task is None:
            ago = request.headers.get(SENT_AGO, "")
            known = time.monotonic() - self._known_since.get(sub, self.started)
            if is_digits(ago) and (len(ago) > 15 or int(ago) / 1000 > known):
                return _not_known()
            adds = self._adds.setdefault(sub, set())
            adding = request.url.path == BINDER_ADD
            if adding and len(adds) >= MAX_RUNNING_ADDS:
                return JSONResponse(
                    {"ok": False, "error": "busy", "message": STILL_ADDING, "retry_after": 5},
                    429,
                    headers={"Cache-Control": "no-store", "Retry-After": "5"},
                )
            task = asyncio.ensure_future(work())
            mine[save_id] = task
            if adding:
                adds.add(task)
                task.add_done_callback(adds.discard)
            for old in [k for k, v in mine.items() if v.done()][: max(0, len(mine) - KEEP_ANSWERS)]:
                del mine[old]
                self._known_since[sub] = time.monotonic()
        made = await asyncio.shield(task)
        return Response(made.body, made.status_code, {**made.headers, ANSWERED: "again" if again else "1"})
