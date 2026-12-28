from __future__ import annotations

import functools
import time
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import Response

from .decks import DeckError, may_have_changed

if TYPE_CHECKING:
    from .decks import DeckService

HEADER = "X-Save-Id"
MAX_ID = 64
KEEP = 200
GIVEN_UP = "The page stopped waiting for this change, so it was not made. Send it again."
SENT_TWICE = "This change was already sent, so it was not made a second time."


@dataclass
class Save:
    running: bool = True
    given_up: bool = False
    proposal_id: str = ""


current_save: ContextVar[Save | None] = ContextVar("current_save", default=None)


def applying(proposal_id: str) -> None:
    save = current_save.get()
    if save is not None:
        save.proposal_id = proposal_id


class Saves:
    def __init__(self, decks: DeckService):
        self.decks = decks
        self.started = time.monotonic()
        self._saves: dict[str, dict[str, Save]] = {}

    def _put(self, sub: str, save_id: str, save: Save) -> None:
        mine = self._saves.setdefault(sub, {})
        mine[save_id] = save
        for old in [k for k, v in mine.items() if not v.running][: max(0, len(mine) - KEEP)]:
            del mine[old]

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
        return "part" if may_have_changed(row.get("result") or {}) else "absent"

    def check(self, sub: str, save_id: str) -> dict[str, Any]:
        save = self._get(sub, save_id)
        if save is None:
            save = Save(running=False)
            self._put(sub, save_id, save)
        state = "absent" if save.given_up else self._outcome(sub, save)
        if state == "absent":
            save.given_up = True
        return {"state": state, "up_seconds": round(time.monotonic() - self.started, 1)}

    def numbered(self, handler: Callable[..., Awaitable[Response]]) -> Callable[..., Awaitable[Response]]:
        @functools.wraps(handler)
        async def run(request: Request, who: Any) -> Response:
            save_id = request.headers.get(HEADER, "")
            if not save_id:
                return await handler(request, who)
            if len(save_id) > MAX_ID or not save_id.isalnum():
                raise DeckError("invalid", f"{HEADER} must be up to {MAX_ID} letters and digits.")
            before = self._get(who.sub, save_id)
            if before is not None:
                if before.given_up:
                    raise DeckError("changed", GIVEN_UP)
                if self._outcome(who.sub, before) != "absent":
                    raise DeckError("already_applied", SENT_TWICE)
            save = Save()
            self._put(who.sub, save_id, save)
            token = current_save.set(save)
            try:
                return await handler(request, who)
            finally:
                save.running = False
                current_save.reset(token)

        return run
