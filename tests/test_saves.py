from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from mtg_gateway.decks import DeckError
from mtg_gateway.saves import GIVEN_UP, KEEP, SENT_TWICE, Saves, applying


class Decks:
    def __init__(self) -> None:
        self.rows: dict[str, dict[str, Any]] = {}
        self.running: set[str] = set()
        self.db = SimpleNamespace(get_proposal=lambda pid, sub: self.rows.get(pid))

    def is_running(self, pid: str) -> bool:
        return pid in self.running


WHO = SimpleNamespace(sub="user-1")


def _request(save_id: str) -> Any:
    return SimpleNamespace(headers={"X-Save-Id": save_id} if save_id else {})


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
