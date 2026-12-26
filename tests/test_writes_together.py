from __future__ import annotations

import ast
import asyncio
import contextvars
import copy
import inspect
from collections.abc import Iterator
from pathlib import Path

import pytest

import mtg_gateway
from mtg_gateway.decks import DeckError

from .conftest import COLLECTION, Stack, stack_with
from .test_account_actions import _browser_apply
from .test_binder_correctness import _seed, _slime
from .test_browse_collection import api, linked
from .test_decks_and_proxy import linked_user

stack_options = stack_with(COLLECTION)

SRC = Path(mtg_gateway.__file__).parent
SUB = "user-1"
READS = {"_record", "_records_for", "whole_records"}
WRITES = {"collection_add", "collection_set", "collection_delete", "clear_collection", "add_deck_tag"}


def _slow(stack: Stack, seconds: float = 0.03) -> None:
    answer = stack.ark.transport.handler

    async def slow(request):
        await asyncio.sleep(seconds)
        out = answer(request)
        out = await out if inspect.isawaitable(out) else out
        await asyncio.sleep(seconds)
        return out

    stack.ark.transport.handler = slow


PLUS = ("POST", "/collection/api/rows/1", {"delta": 1, "name": "Acidic Slime"})
MINUS = ("POST", "/collection/api/rows/1", {"delta": -1, "name": "Acidic Slime"})
PLAYED = ("POST", "/collection/api/rows/1", {"condition": "HP", "name": "Acidic Slime"})
ADD = ("POST", "/collection/api/add", {"items": [{"name": "Acidic Slime"}]})
ADD_NEW = ("POST", "/collection/api/add", {"items": [{"name": "Cultivate"}]})


@pytest.mark.parametrize(
    ("presses", "left"),
    [
        ((PLUS, PLUS), 4),
        ((PLUS, PLUS, PLUS), 5),
        ((PLUS, MINUS), 2),
        ((PLUS, PLAYED), 3),
        ((PLAYED, PLUS), 3),
        ((ADD, PLUS), 4),
        ((PLUS, ADD), 4),
        ((ADD, ADD), 4),
    ],
    ids=["plus twice", "plus three times", "plus and minus", "plus, condition", "condition, plus"]
    + ["add, plus", "plus, add", "add twice"],
)
async def test_presses_at_the_same_time_all_count(stack: Stack, presses: tuple, left: int) -> None:
    _seed(stack, 3)
    b = await linked(stack)
    try:
        csrf = await b.csrf("/collection")
        _slow(stack)
        done = await asyncio.gather(*[api(b, m, path, dict(body), csrf=csrf) for m, path, body in presses])
        assert [r.status_code for r in done] == [200] * len(presses), [r.text for r in done]
        assert sum(_slime(stack).values()) == left, _slime(stack)
    finally:
        await b.aclose()


async def test_a_new_card_added_twice_at_once_is_one_entry_of_two(stack: Stack) -> None:
    _seed(stack, 3)
    b = await linked(stack)
    try:
        csrf = await b.csrf("/collection")
        _slow(stack)
        done = await asyncio.gather(*[api(b, *ADD_NEW, csrf=csrf) for _ in range(2)])
        assert [r.status_code for r in done] == [200, 200], [r.text for r in done]
        rows = [
            r["quantity"]
            for r in stack.ark.collections["alice"].values()
            if r["card"]["oracleCard"]["name"] == "Cultivate"
        ]
        assert rows == [2], rows
    finally:
        await b.aclose()


async def test_a_partial_removal_and_a_plus_at_once_both_count(stack: Stack) -> None:
    _seed(stack, 3)
    stack.ark.collections["alice"][1]["quantity"] = 5
    b = await linked(stack)
    try:
        csrf = await b.csrf("/collection")
        service = stack.gw.collection
        _slow(stack)
        await asyncio.gather(service.remove(SUB, 1, 2, name="Acidic Slime"), api(b, *PLUS, csrf=csrf))
        assert _slime(stack) == {1: 4}
    finally:
        await b.aclose()


async def test_a_card_added_while_the_binder_is_cleared_is_never_lost(stack: Stack) -> None:
    _seed(stack, 3)
    b = await linked(stack)
    try:
        csrf = await b.csrf("/collection")
        r = await b.http.post("/collection", data={"csrf": csrf, "action": "clear"})
        pid = r.headers["location"].rsplit("/", 1)[1]
        _slow(stack)
        done, added = await asyncio.gather(_browser_apply(stack.h, pid), api(b, *ADD, csrf=csrf))
        assert added.status_code == 200, added.text
        row = stack.gw.decks.db.get_snapshot(done["result"]["snapshot_id"], SUB)
        kept = sum(c["quantity"] for c in row["deck"]["cards"] if c["name"] == "Acidic Slime")
        assert kept + sum(_slime(stack).values()) == 3, (kept, _slime(stack))
    finally:
        await b.aclose()


async def test_two_tags_added_at_once_get_their_own_places(stack: Stack) -> None:
    await linked_user(stack)
    _slow(stack)
    decks = stack.gw.decks
    await asyncio.gather(decks.add_tag(SUB, "42", "budget"), decks.add_tag(SUB, "42", "tribal"))
    places = [r["position"] for r in stack.ark.deck_tags[42]]
    assert len(set(places)) == len(places) >= 2, places
    both = await asyncio.gather(
        decks.add_tag(SUB, "42", "Spicy"), decks.add_tag(SUB, "42", "Spicy"), return_exceptions=True
    )
    assert sum(isinstance(x, DeckError) for x in both) == 1, both


def _called(node: ast.AST) -> str:
    f = getattr(node, "func", None)
    return f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""


def _calls(node: ast.AST, held: bool = False) -> Iterator[tuple[str, bool]]:
    if isinstance(node, ast.AsyncWith) and any(_called(i.context_expr) == "write_turn" for i in node.items):
        held = True
    if isinstance(node, ast.Call):
        yield _called(node), held
    for child in ast.iter_child_nodes(node):
        yield from _calls(child, held)


def _outside_a_turn(sources: dict[str, str]) -> list[str]:
    funcs = [
        (name, node)
        for name, text in sources.items()
        for node in ast.walk(ast.parse(text))
        if isinstance(node, ast.AsyncFunctionDef)
    ]
    calls = [(name, node.name, call, held) for name, node in funcs for call, held in _calls(node)]
    writers = {fn for _, fn, call, _ in calls if call in WRITES}
    out = []
    for name, fn in sorted({(n, f) for n, f, call, _ in calls if call in WRITES}):
        mine = [(call, held) for n, f, call, held in calls if (n, f) == (name, fn)]
        own = all(held for call, held in mine if call in WRITES | READS)
        above = fn
        seen: set[str] = set()
        while not own and above not in seen:
            seen.add(above)
            uses = [(f, held) for _, f, call, held in calls if call == above and f != above]
            if uses and all(held for _, held in uses):
                own = True
            elif len({f for f, _ in uses}) == 1:
                above = uses[0][0]
        if not own:
            out.append(f"{name}:{fn}")
    assert writers
    return out


def _sources() -> dict[str, str]:
    skip = {"archidekt.py", "archidekt_account.py"}
    return {
        p.relative_to(SRC).as_posix(): p.read_text("utf-8")
        for p in sorted(SRC.rglob("*.py"))
        if p.name not in skip
    }


def test_every_binder_write_is_read_and_written_in_one_turn() -> None:
    assert _outside_a_turn(_sources()) == []


PLANTED = """
class S:
    async def good(self, sub, rid):
        async with self.decks.write_turn(sub, "binder"):
            rec = await self._record(sub, rid)
            await self._run(sub, lambda t: self.client.collection_set(t, rec, quantity=1))

    async def bare(self, sub, rid):
        rec = await self._record(sub, rid)
        await self._run(sub, lambda t: self.client.collection_set(t, rec, quantity=1))

    async def read_before(self, sub, rid):
        rec = await self._record(sub, rid)
        async with self.decks.write_turn(sub, "binder"):
            await self._run(sub, lambda t: self.client.collection_delete(t, [rid]))

    async def inner(self, sub, rec):
        await self._run(sub, lambda t: self.client.collection_add(t, rec))

    async def outer(self, sub):
        async with self.decks.write_turn(sub, "binder"):
            await self.inner(sub, {})
"""


def test_the_turn_check_finds_a_planted_write() -> None:
    assert _outside_a_turn({"planted.py": PLANTED}) == ["planted.py:bare", "planted.py:read_before"]


async def test_a_whole_read_that_a_write_overtook_is_not_kept(stack: Stack) -> None:
    _seed(stack, 3)
    b = await linked(stack)
    try:
        csrf = await b.csrf("/collection")
        service = stack.gw.collection
        read = service.client.collection_page

        async def overtaken(token, uid, **kw):
            body = copy.deepcopy(await read(token, uid, **kw))
            service.client.collection_page = read
            r = await api(b, *PLUS, csrf=csrf)
            assert r.status_code == 200, r.text
            return body

        service.client.collection_page = overtaken
        await service.whole(SUB)
        records, _tags, _complete = await service.whole(SUB)
        assert next(r["quantity"] for r in records if r["id"] == 1) == 3
    finally:
        await b.aclose()


async def test_an_import_reads_again_what_changed_while_it_got_ready(stack: Stack, monkeypatch) -> None:
    from mtg_gateway import collection, collection_tags
    from mtg_gateway.collection_bulk import BulkJobs

    monkeypatch.setattr(collection, "WHOLE_READ_SIZE", 2)
    _seed(stack, 5)
    b = await linked(stack)
    try:
        csrf = await b.csrf("/collection")
        service = stack.gw.collection
        whole = collection_tags.whole_records

        async def overtaken(decks, sub, **kw):
            got = copy.deepcopy(await whole(decks, sub, **kw))
            assert (await api(b, *PLUS, csrf=csrf)).status_code == 200
            return got

        monkeypatch.setattr(collection_tags, "whole_records", overtaken)
        found = collection._Found()
        jobs = BulkJobs.__new__(BulkJobs)
        jobs.service = service
        await jobs._prime(SUB, found, [{"name": n} for n in "abcdef"])
        assert found.tried_whole
        await service.add(SUB, [{"name": "Acidic Slime"}], source="test", found=found)
        assert _slime(stack) == {1: 4}
    finally:
        await b.aclose()


async def test_a_tag_change_during_an_add_is_seen_by_the_next_one(stack: Stack) -> None:
    from mtg_gateway import collection

    _seed(stack, 3)
    b = await linked(stack)
    try:
        await b.csrf("/collection")
        service = stack.gw.collection
        write = service.client.collection_set

        async def overtaken(token, rec, **kw):
            out = await write(token, rec, **kw)
            await asyncio.create_task(asyncio.to_thread(lambda: None))
            contextvars.Context().run(service._on_write, SUB, "/collection/modifyTag/1/")
            stack.ark.collections["alice"][1]["quantity"] = 9
            service.client.collection_set = write
            return out

        service.client.collection_set = overtaken
        found = collection._Found()
        for _ in range(2):
            await service.add(SUB, [{"name": "Acidic Slime"}], source="test", found=found)
        assert _slime(stack) == {1: 10}
    finally:
        await b.aclose()
