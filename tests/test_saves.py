from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any

import pytest
from starlette.responses import JSONResponse, Response

from mtg_gateway.decks import DeckError
from mtg_gateway.saves import GIVEN_UP, KEEP, SENT_TWICE, Answers, Saves, applying, asking, warned


class Decks:
    def __init__(self) -> None:
        self.rows: dict[str, dict[str, Any]] = {}
        self.running: set[str] = set()
        self.rejected: list[str] = []
        self.db = SimpleNamespace(get_proposal=lambda pid, sub: self.rows.get(pid))

    def reject(self, sub: str, pid: str, *, via: str) -> None:
        self.rejected.append(pid)

    def is_running(self, pid: str) -> bool:
        return pid in self.running


WHO = SimpleNamespace(sub="user-1", via="browser")


def _request(save_id: str) -> Any:
    async def body() -> bytes:
        return b""

    async def stream() -> AsyncIterator[bytes]:
        yield b""

    return SimpleNamespace(
        url=SimpleNamespace(path="/collection/api/add"),
        headers={"X-Save-Id": save_id} if save_id else {},
        body=body,
        stream=stream,
    )


async def _send(saves: Saves, save_id: str, pid: str = "p1", state: str = "applied") -> list[str]:
    made: list[str] = []

    async def handler(request: Any, who: Any) -> str:
        applying(pid)
        assert saves.check(who.sub, save_id or "none")["state"] in ("saving", "absent")
        saves.decks.rows[pid] = {"state": state, "result": {}}
        made.append(pid)
        return "answer"

    assert await saves.numbered(handler)(_request(save_id), WHO) == "answer"
    return made


async def test_a_save_is_told_as_saved_and_never_made_a_second_time() -> None:
    saves = Saves(Decks())
    await _send(saves, "a1")
    assert saves.check("user-1", "a1")["state"] == "saved"
    with pytest.raises(DeckError, match=SENT_TWICE):
        await _send(saves, "a1")


async def test_a_save_the_gateway_never_saw_is_refused_when_it_comes_in_late() -> None:
    saves = Saves(Decks())
    assert saves.check("user-1", "a1")["state"] == "absent"
    with pytest.raises(DeckError, match=GIVEN_UP):
        await _send(saves, "a1")


async def test_another_members_question_says_nothing_about_a_save_and_stops_nothing() -> None:
    saves = Saves(Decks())
    assert saves.check("user-2", "a1")["state"] == "absent"
    await _send(saves, "a1")
    assert saves.check("user-1", "a1")["state"] == "saved"
    assert saves.check("user-2", "a1")["state"] == "absent"


@pytest.mark.parametrize(
    ("row", "want"),
    [
        ({"state": "applying"}, "saving"),
        ({"state": "pending"}, "absent"),
        ({"state": "failed", "result": {"error": "unavailable"}}, "absent"),
        ({"state": "failed", "result": {"sent_entries": 1}}, "part"),
        ({"state": "failed", "result": {"answer_lost": True}}, "part"),
    ],
)
async def test_what_a_save_that_did_not_finish_says(row: dict[str, Any], want: str) -> None:
    saves = Saves(Decks())
    await _send(saves, "a1")
    saves.decks.rows["p1"] = row
    assert saves.check("user-1", "a1")["state"] == want


async def test_a_save_still_running_behind_its_answer_is_saving() -> None:
    saves = Saves(Decks())
    await _send(saves, "a1", state="pending")
    saves.decks.running.add("p1")
    assert saves.check("user-1", "a1")["state"] == "saving"


@pytest.mark.parametrize("bad", ["a" * 65, "a b", "../x"])
async def test_a_number_that_is_no_number_is_refused(bad: str) -> None:
    with pytest.raises(DeckError):
        await _send(Saves(Decks()), bad)


async def test_only_the_last_saves_of_a_member_are_kept() -> None:
    saves = Saves(Decks())
    for n in range(KEEP + 5):
        saves.check("user-1", f"a{n}")
    assert len(saves._saves["user-1"]) == KEEP
    assert "a4" not in saves._saves["user-1"] and f"a{KEEP + 4}" in saves._saves["user-1"]


async def test_a_question_nobody_saw_is_taken_back() -> None:
    saves = Saves(Decks())

    async def handler(request: Any, who: Any) -> str:
        asking("p9")
        return "question"

    await saves.numbered(handler)(_request("a1"), WHO)
    assert saves.decks.rejected == []
    assert saves.check("user-1", "a1")["state"] == "absent"
    assert saves.decks.rejected == ["p9"]


async def test_the_warnings_of_a_save_are_told_with_its_outcome() -> None:
    saves = Saves(Decks())

    async def handler(request: Any, who: Any) -> str:
        applying("p1")
        saves.decks.rows["p1"] = {"state": "applied", "result": {}}
        warned(["The deck now breaks its format's rules: size."])
        return "answer"

    await saves.numbered(handler)(_request("a1"), WHO)
    assert saves.check("user-1", "a1")["warnings"] == ["The deck now breaks its format's rules: size."]


async def test_after_old_saves_are_dropped_the_gateway_claims_only_what_it_still_knows() -> None:
    saves = Saves(Decks())
    saves.started -= 1000
    assert saves.check("user-1", "a1")["up_seconds"] >= 1000
    for n in range(KEEP + 5):
        await _send(saves, f"b{n}", pid=f"p{n}")
    assert saves.check("user-1", "b0")["up_seconds"] < 1000


async def test_a_request_sent_twice_gets_the_same_answer_and_works_once() -> None:
    answers, worked = Answers(), []

    async def work() -> Response:
        worked.append(1)
        await asyncio.sleep(0)
        return JSONResponse({"ok": True, "n": len(worked)}, headers={"Cache-Control": "no-store"})

    first, second = await asyncio.gather(*(answers.once("user-1", _request("a1"), work) for _ in range(2)))
    assert first.body == second.body and worked == [1]
    assert second.headers["cache-control"] == "no-store"
    await answers.once("user-2", _request("a1"), work)
    await answers.once("user-1", _request("a2"), work)
    await answers.once("user-1", _request(""), work)
    assert len(worked) == 4


async def test_a_request_that_broke_off_is_not_done_again_under_its_number() -> None:
    answers, worked = Answers(), []

    async def work() -> Response:
        worked.append(1)
        raise RuntimeError("the database is locked")

    with pytest.raises(RuntimeError):
        await answers.once("user-1", _request("a1"), work)
    second = await answers.once("user-1", _request("a1"), work)
    assert worked == [1] and second.status_code == 409 and b"not known" in second.body
    assert second.headers["x-mtg-answered"] == "1"
