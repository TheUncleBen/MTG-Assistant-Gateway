from __future__ import annotations

import calendar
import os
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

from mtg_gateway import backup, export_formats, forge, link_disclosure, membership, modes, tool_labels
from mtg_gateway.db import Database
from mtg_gateway.decks import row_line

from .conftest import COLLECTION, Stack, stack_with
from .test_decks_and_proxy import linked_user
from .test_forge import FakeForge, _ran
from .test_forge_jobs import _service

stack_options = stack_with(COLLECTION)


class LateForge(FakeForge):
    def handler(self, request: httpx.Request) -> httpx.Response:
        done = super().handler(request)
        if request.method == "POST" and request.url.path == "/jobs":
            raise httpx.ReadTimeout("late")
        return done


async def test_a_lost_answer_to_a_start_says_games_may_be_running(tmp_path: Path) -> None:
    fake = LateForge()
    _, reports = _service(tmp_path, fake)
    out = await _ran(reports, "alice", "42", games=300, options={"seed": 1})
    assert len(fake.jobs) >= 1
    said = str(out["forge"]["error"])
    assert "may be running there" in said and "no Forge games were played" not in said
    health = forge.ForgeError("unavailable", forge.FORGE_UNREACHABLE)
    assert "no Forge games were played" in str(health)


def proposal(db: Database, pid: str, expires: int) -> None:
    now = int(time.time())
    with db.tx() as c:
        c.execute(
            "INSERT INTO proposals (id, owner_sub, deck_id, kind, state, baseline_fingerprint, diff_text, "
            "changes_json, created_at, expires_at) "
            "VALUES (?, 'u', '42', 'edit', 'pending', 'x', '', '[]', ?, ?)",
            (pid, now - 50, expires),
        )


def test_the_admin_count_leaves_out_changes_whose_time_is_over(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.sqlite")
    db.upsert_user("u", email=None, name=None, preferred_username=None, groups=[])
    now = int(time.time())
    proposal(db, "old", now - 10)
    proposal(db, "new", now + 1000)
    assert db.overview_counts()["proposals"] == {"expired": 1, "pending": 1}


async def test_the_deck_sheet_writes_the_formats_name(stack: Stack) -> None:
    await linked_user(stack)
    deck = await stack.gw.decks.get_own_deck(stack.h.idp.user["sub"], "42")
    deck.format = "paupercommander"
    lines = [text for kind, text in export_formats.pdf_lines(deck) if kind == "row"]
    assert any(x.startswith("Pauper EDH · ") for x in lines), lines
    assert not any("paupercommander" in x for x in lines)


def test_a_restore_says_its_time_in_short() -> None:
    year = time.gmtime().tm_year
    at = calendar.timegm((year, 1, 1, 11, 53, 0, 0, 0, 0))
    row = {"kind": "restore", "taken": "x", "taken_at": at, "changes": 3}
    assert row_line(row) == "Put the deck back as it stood on Jan 1, 11:53 UTC (3 changes)"
    other = calendar.timegm((year - 1, 1, 1, 11, 53, 0, 0, 0, 0))
    assert f"on Jan 1, {year - 1}, 11:53 UTC" in row_line({**row, "taken_at": other})
    old = {"kind": "restore", "taken": "2026-10-31 21:30 UTC", "changes": 3}
    assert row_line(old) == "Put the deck back as it stood on 2026-10-31 21:30 UTC (3 changes)"


async def test_a_restore_proposal_keeps_its_moment(stack: Stack) -> None:
    await linked_user(stack)
    decks, sub = stack.gw.decks, stack.h.idp.user["sub"]
    made = await decks.propose(sub, "42", [{"action": "add", "card_name": "Opt"}])
    done = await decks.apply(sub, made["proposal_id"], via="browser")
    back = await decks.propose_restore(sub, done["snapshot_id"])
    head = back["rows"][0]
    taken_at = decks.snapshot(sub, done["snapshot_id"])["taken_at"]
    assert head["taken_at"] == taken_at and head["taken"].endswith("UTC")
    assert head["taken"] not in back["diff"]
    again = await decks.apply(sub, back["proposal_id"], via="browser")
    assert again["state"] == "applied", again


def cut_off(monkeypatch: pytest.MonkeyPatch) -> None:
    def full(src: Any, out: Any) -> None:
        out.write(src.read(2000))
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(backup.shutil, "copyfileobj", full)


def test_a_copy_that_was_cut_off_is_taken_away(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = Database(tmp_path / "g.sqlite")
    with monkeypatch.context() as m:
        cut_off(m)
        backup.export_now(db, tmp_path / "b", 14, tmp_path / "c")
    assert list((tmp_path / "c").iterdir()) == [] and backup.last_run["copy_error"] == "OSError"
    stopped = tmp_path / "c" / "mtg-gateway-20260101T000000Z.tmp"
    running = tmp_path / "c" / "mtg-gateway-20260102T000000Z.tmp"
    other = tmp_path / "c" / "mine.tmp"
    for f in (stopped, running, other):
        f.write_bytes(b"half")
    for f in (stopped, other):
        os.utime(f, (time.time() - 3 * 86400,) * 2)
    backup.export_now(db, tmp_path / "b", 14, tmp_path / "c")
    left = {x.name for x in (tmp_path / "c").iterdir()}
    assert stopped.name not in left and {running.name, other.name} < left
    assert len([x for x in left if x.endswith(".sqlite")]) == 1


def test_a_note_about_a_chat_card_is_not_part_of_the_ask() -> None:
    noted = {raw for raw, words in tool_labels.TOOLS.items() if words.note}
    assert noted == {
        "confirm_waiting",
        "get_apply_result",
        "get_proposal",
        "confirm_proposal",
        "undo_proposal",
        "propose_rest",
    }
    assert not [w.ask for w in tool_labels.TOOLS.values() if "(" in w.ask]


def test_no_two_tools_are_asked_for_with_the_same_words() -> None:
    asks = [w.ask for w in tool_labels.TOOLS.values()]
    assert len(asks) == len(set(asks))
    assert [a for a in asks if "Bookmark this deck" in a] == ["Bookmark this deck"]


def test_deleting_a_category_is_called_deleting() -> None:
    texts = modes.CATEGORY_DELETING
    assert set(texts) == {modes.CATEGORY_COMMANDER_CONFIRM, modes.CATEGORY_COUNTS_CONFIRM}
    for said in texts.values():
        assert "Deleting it can change" in said and "Changing" not in said


def test_words_other_groups_asked_for() -> None:
    assert "Your connected assistants stay connected." in membership.SIGN_IN_AGAIN
    assert "An assistant can only propose them" in str(vars(link_disclosure))
