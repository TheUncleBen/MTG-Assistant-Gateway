from __future__ import annotations

import ast
import copy
import re
from pathlib import Path
from typing import Any

import httpx
import pytest

import mtg_gateway
from mtg_gateway import decks as decks_mod
from mtg_gateway.collection import CollectionError
from mtg_gateway.decks import BROWSER_CLIENT, DeckError, current_client

from .conftest import AUTO, Stack, stack_with
from .test_account_actions import _contest_ready
from .test_browse_collection import api
from .test_collection_page import NAV, _seed, linked
from .test_decks_and_proxy import linked_user
from .test_folder_move_delete import SUB, _setup
from .test_profile_page import _stamp

stack_options = stack_with(AUTO.but(scryfall=True))
SRC = Path(mtg_gateway.__file__).parent


class StopsAt:
    def __init__(self, stack: Stack, n: int, *, lands: bool = False, only: str = "", blind: bool = False):
        self.inner = stack.ark.transport.handler
        self.n, self.lands, self.only, self.sent, self.blind = n, lands, only, 0, blind
        stack.ark.transport.handler = self

    def __call__(self, request: httpx.Request) -> httpx.Response:
        write = request.method != "GET" and "/rest-auth/" not in request.url.path
        if write and self.only in request.url.path:
            self.sent += 1
            if self.sent >= self.n:
                if self.lands:
                    self.inner(request)
                    raise httpx.ReadTimeout("no answer", request=request)
                return httpx.Response(503, json={"detail": "down"})
        if self.blind and self.sent >= self.n and "/collection/" in request.url.path:
            return httpx.Response(503, json={"detail": "down"})
        return self.inner(request)


def _tag(stack: Stack, name: str) -> int:
    ark = stack.ark
    ark.next_collection_tag_id += 1
    tid = ark.next_collection_tag_id
    ark.collection_tag_lists.setdefault("alice", {})[tid] = {"id": tid, "name": name, "color": "#1ebb6c"}
    return tid


def _ticked(stack: Stack) -> list[str]:
    return [f"{i} {r['card']['oracleCard']['name']}" for i, r in stack.ark.collections["alice"].items()]


async def _bulk(b: Any, **data: Any) -> str:
    csrf = await b.csrf("/collection")
    r = await b.http.post("/collection", data={"csrf": csrf, "action": "bulk", **data})
    assert r.status_code == 303, r.text
    return (await b.http.get(r.headers["location"], headers=NAV)).text


BULK: dict[str, tuple[dict[str, Any], str]] = {
    "condition": ({"do": "condition", "condition": "LP"}, "changed"),
    "finish": ({"do": "finish", "finish": "etched"}, "changed"),
    "tags": ({"do": "tags", "tags": ["trade"]}, "changed"),
    "addtag": ({"do": "addtag", "tags": ["trade"]}, "changed"),
    "remove": ({"do": "remove"}, "removed"),
}


@pytest.mark.parametrize("do", BULK)
async def test_a_binder_change_that_stops_says_how_far_it_came(stack: Stack, do: str) -> None:
    fields, word = BULK[do]
    b = await linked(stack)
    try:
        _seed(stack, 4)
        for row in stack.ark.collections["alice"].values():
            row["card"]["options"] = ["Normal", "Foil", "Etched"]
        _tag(stack, "trade")
        sel = _ticked(stack)
        StopsAt(stack, 3)
        page = await _bulk(b, sel=sel, **fields)
        assert f"2 cards {word}, then it stopped: " in page
        assert (">Undo</button>" in page) is (do == "remove")
        assert len(stack.ark.collections["alice"]) == (2 if do == "remove" else 4)
    finally:
        await b.aclose()


async def test_the_undo_of_a_stopped_remove_brings_back_what_went(stack: Stack) -> None:
    b = await linked(stack)
    try:
        _seed(stack, 4)
        tid = _tag(stack, "trade")
        rows = stack.ark.collections["alice"]
        for row in rows.values():
            row["tags"] = [tid]
        was = sorted(r["card"]["id"] for r in rows.values())
        stops = StopsAt(stack, 4)
        page = await _bulk(b, do="remove", sel=_ticked(stack))
        assert "3 cards removed, then it stopped" in page and len(rows) == 1
        stops.n, stops.sent = 3, 0
        csrf = await b.csrf("/collection")
        for left in (1, 0):
            token = re.search(r"name='token' value='([A-Za-z0-9_-]+)'", page)
            assert token, page
            r = await b.http.post(
                "/collection", data={"csrf": csrf, "action": "bulk_restore", "token": token.group(1)}
            )
            page = (await b.http.get(r.headers["location"], headers=NAV)).text
            assert len(rows) == 4 - left
            assert ("put back in your binder, then it stopped" in page) is bool(left)
            stops.n = 100
        assert sorted(r["card"]["id"] for r in rows.values()) == was
        assert all(r["tags"] == [tid] for r in rows.values())
        assert "1 card is back in your binder." in page and ">Undo</button>" not in page
    finally:
        await b.aclose()


async def test_the_card_that_was_being_sent_is_named(stack: Stack) -> None:
    b = await linked(stack)
    try:
        _seed(stack, 2)
        sel = _ticked(stack)
        stop = StopsAt(stack, 1, lands=True, blind=True)
        page = await _bulk(b, do="condition", condition="LP", sel=sel)
        name = sel[0].partition(" ")[2]
        assert "0 cards changed, then it stopped" in page, re.findall(r"<div class=.nt.>(.{0,300})", page)
        assert f"“{name}” was being sent when it stopped, so it may have gone through too." in page
        stop.blind = False
        page = await _bulk(b, do="condition", condition="MP", sel=sel)
        assert "Condition set on 2 cards." in page
    finally:
        await b.aclose()


async def test_a_remove_starts_only_when_the_tags_can_be_kept(stack: Stack, monkeypatch) -> None:
    b = await linked(stack)
    try:
        _seed(stack, 2)
        sel = _ticked(stack)

        async def down(sub: str) -> Any:
            raise CollectionError("unavailable", "Archidekt is down.")

        monkeypatch.setattr(stack.gw.collection, "tags", down)
        csrf = await b.csrf("/collection")
        r = await b.http.post(
            "/collection", data={"csrf": csrf, "action": "bulk", "do": "remove", "sel": sel}
        )
        page = (await b.http.get(r.headers["location"])).text
        said = re.sub(r"<[^>]+>", "", re.search(r"<div class='notice error'.*?</div>", page, re.S).group(0))
        assert said == "Archidekt can&#x27;t be reached right now. Try again later."
        assert len(stack.ark.collections["alice"]) == 2
    finally:
        await b.aclose()


async def test_adding_a_list_that_stops_says_what_went_in(stack: Stack) -> None:
    b = await linked(stack)
    try:
        csrf = await b.csrf("/collection")
        StopsAt(stack, 2)
        items = [{"name": "Sol Ring", "quantity": 1}, {"name": "Cultivate", "quantity": 1}]
        r = await api(b, "POST", "/collection/api/add", {"items": items, "source": "manual"}, csrf=csrf)
        d = r.json()
        assert d["ok"] is False and "Added “Sol Ring”" in d["message"], d
        assert "Then it stopped: " in d["message"], d
    finally:
        await b.aclose()


async def test_a_change_of_many_decks_that_stops_names_all_and_reads_the_list_again(
    stack: Stack, monkeypatch
) -> None:
    b = await linked(stack)
    try:
        ids = _setup(stack)
        decks = stack.gw.decks
        real = decks.move_deck
        again: list[str] = []
        monkeypatch.setattr(decks, "reread_deck_list", again.append)
        kinds = {"202": "invalid", "42": "unavailable"}

        async def move(sub: str, deck_id: str, folder: Any, **kw: Any) -> Any:
            if deck_id in kinds:
                raise DeckError(kinds[deck_id], "It said no.")
            return await real(sub, deck_id, folder, **kw)

        monkeypatch.setattr(decks, "move_deck", move)
        data = {
            "csrf": await b.csrf("/decks"),
            "do": "move",
            "folder_id": str(ids["archive"]),
            "deck_id": ["201", "202", "42"],
        }
        r = await b.http.post("/decks/bulk", data=data)
        page = (await b.http.get(r.headers["location"], headers=NAV)).text
        assert "1 deck changed, then it stopped: It said no." in page
        assert "1 could not be changed: “Loose deck” (It said no)." in page
        assert again == [SUB]
    finally:
        await b.aclose()


async def test_a_profile_save_that_stops_says_what_was_saved(stack: Stack) -> None:
    b = await linked(stack)
    try:
        stack.ark.account.profile("alice")
        StopsAt(stack, 2)
        data = {
            "csrf": await b.csrf("/account/details"),
            "shown": _stamp(b),
            "action": "profile",
            "username": "alice2",
            "bio": "New words",
        }
        r = await b.http.post("/account/profile", data=data)
        assert "Your bio went to Archidekt, then it stopped: " in r.text
        assert stack.ark.account.profile("alice")["profile"]["bio"]
    finally:
        await b.aclose()


async def _stopped(stack: Stack, made: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    with pytest.raises(DeckError) as said:
        await stack.gw.decks.apply(SUB, made["proposal_id"], via=decks_mod.REVIEW_PAGE)
    return str(said.value), stack.gw.db.get_proposal(made["proposal_id"], SUB)


async def test_removed_cards_deleted_in_part_are_never_said_to_be_unchanged(stack: Stack) -> None:
    await linked_user(stack)
    current_client.set(BROWSER_CLIENT)
    for _ in range(3):
        stack.ark.add_removed_row(42, "Cultivate")
    made = await stack.gw.decks.propose_action(SUB, "purge_removed", deck_id="42", card="Cultivate")
    StopsAt(stack, 2)
    said, row = await _stopped(stack, made)
    assert "1 of 3 removed cards were deleted first." in said and "Nothing was changed" not in said, said
    assert row["state"] == "failed", row


async def test_a_contest_entry_that_stops_says_the_description_changed(stack: Stack) -> None:
    await linked_user(stack)
    current_client.set(BROWSER_CLIENT)
    _contest_ready(stack.ark)
    stack.ark.account.entries.clear()
    made = await stack.gw.decks.propose_action(
        SUB, "contest_enter", deck_id="42", contest="880", summary="Ramp"
    )
    StopsAt(stack, 2)
    said, row = await _stopped(stack, made)
    assert "description was already changed to your summary" in said, said
    assert "Nothing was changed" not in said and row["state"] == "failed", (said, row)
    assert row["result"]["snapshot_id"] in said


async def test_the_first_write_refused_still_says_nothing_changed(stack: Stack) -> None:
    await linked_user(stack)
    current_client.set(BROWSER_CLIENT)
    for _ in range(2):
        stack.ark.add_removed_row(42, "Cultivate")
    made = await stack.gw.decks.propose_action(SUB, "purge_removed", deck_id="42", card="Cultivate")
    StopsAt(stack, 1)
    said, _row = await _stopped(stack, made)
    assert "deleted first" not in said, said


class LandsLate:
    def __init__(self, stack: Stack, n: int, late: int):
        self.ark, self.inner = stack.ark, stack.ark.transport.handler
        self.n, self.late, self.sent, self.old = n, late, 0, {}
        stack.ark.transport.handler = self

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.method != "GET" and "/rest-auth/" not in request.url.path:
            self.sent += 1
            if self.sent == self.n:
                self.old = copy.deepcopy(self.ark.collections.get("alice", {}))
                self.inner(request)
                raise httpx.ReadTimeout("no answer", request=request)
        elif self.sent >= self.n and self.late and "/collection" in request.url.path:
            self.late -= 1
            now, self.ark.collections["alice"] = self.ark.collections["alice"], self.old
            try:
                return self.inner(request)
            finally:
                self.ark.collections["alice"] = now
        return self.inner(request)


async def _undone(b: Any, page: str) -> str:
    token = re.search(r"name='token' value='([A-Za-z0-9_-]+)'", page)
    assert token, page
    data = {"csrf": await b.csrf("/collection"), "action": "bulk_restore", "token": token.group(1)}
    r = await b.http.post("/collection", data=data)
    return (await b.http.get(r.headers["location"], headers=NAV)).text


async def test_a_card_that_went_back_unanswered_is_never_added_twice(stack: Stack) -> None:
    b = await linked(stack)
    try:
        _seed(stack, 3)
        rows = stack.ark.collections["alice"]
        was = sorted((r["card"]["id"], r["quantity"]) for r in rows.values())
        page = await _bulk(b, do="remove", sel=_ticked(stack))
        LandsLate(stack, 2, 1)
        page = await _undone(b, page)
        assert "3 cards are back in your binder." in page
        rows = stack.ark.collections["alice"]
        assert sorted((r["card"]["id"], r["quantity"]) for r in rows.values()) == was
    finally:
        await b.aclose()


@pytest.mark.parametrize(("n", "had"), [(1, False), (2, False), (1, True)])
async def test_adding_a_list_names_the_card_that_was_being_sent(
    stack: Stack, monkeypatch, n: int, had: bool
) -> None:
    b = await linked(stack)
    try:
        csrf = await b.csrf("/collection")
        names = ("Sol Ring", "Cultivate", "Counterspell")
        items = [{"name": x, "quantity": 1} for x in names]
        if had:
            await api(b, "POST", "/collection/api/add", {"items": items, "source": "manual"}, csrf=csrf)

        async def down(*_: Any) -> None:
            raise CollectionError("unavailable", "Down.")

        monkeypatch.setattr(stack.gw.collection, "read_back", down)
        LandsLate(stack, n, 0)
        r = await api(b, "POST", "/collection/api/add", {"items": items, "source": "manual"}, csrf=csrf)
        said = r.json()["message"]
        assert ("Added “Sol Ring”" in said) is (n == 2), said
        what = "its count may have gone up already" if had else "it may be in your binder already"
        assert f"“{names[n - 1]}” was being sent when it stopped, so {what}" in said, said
    finally:
        await b.aclose()


async def test_a_second_read_that_fails_is_not_taken_for_a_no(stack: Stack, monkeypatch) -> None:
    b = await linked(stack)
    try:
        landed: list[Any] = [None, CollectionError("unavailable", "Down.")]

        async def read(*_: Any) -> Any:
            got = landed.pop(0)
            if got is not None:
                raise got

        monkeypatch.setattr(stack.gw.collection, "_landed", read)
        with pytest.raises(CollectionError):
            await stack.gw.collection.read_back(SUB, {})
        assert landed == []
    finally:
        await b.aclose()


class DeckReads:
    def __init__(self, stack: Stack, reads: list[str]):
        self.ark, self.inner = stack.ark, stack.ark.transport.handler
        self.reads, self.old = list(reads), None
        stack.ark.transport.handler = self

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if (
            self.old is None
            and request.method != "GET"
            and ("modifyCards" in path or re.search(r"/decks/42/", path))
        ):
            self.old = copy.deepcopy(self.ark.decks[42])
            self.inner(request)
            raise httpx.ReadTimeout("no answer", request=request)
        if self.old is not None and request.method == "GET" and path == "/api/decks/42/" and self.reads:
            if self.reads.pop(0) == "fails":
                return httpx.Response(503, json={"detail": "down"})
            now, self.ark.decks[42] = self.ark.decks[42], self.old
            try:
                return self.inner(request)
            finally:
                self.ark.decks[42] = now
        return self.inner(request)


@pytest.mark.parametrize("kind", ["cards", "details"])
@pytest.mark.parametrize("reads", [["late", "fails"], ["fails", "late"], ["fails", "fails"], ["late"]])
async def test_an_edit_that_may_have_landed_is_never_said_to_be_unchanged(
    stack: Stack, kind: str, reads: list[str]
) -> None:
    await linked_user(stack)
    current_client.set(BROWSER_CLIENT)
    decks = stack.gw.decks
    if kind == "cards":
        change = {"action": "set_quantity", "card_name": "Cultivate", "quantity": 2}
        made = await decks.propose(SUB, "42", [change])
    else:
        made = await decks.propose_deck_details(SUB, "42", {"name": "New name"})
    DeckReads(stack, reads)
    try:
        out = await decks.apply(SUB, made["proposal_id"], via=decks_mod.REVIEW_PAGE)
        assert out["state"] == "applied", out
    except DeckError as exc:
        assert "Nothing was changed" not in str(exc), exc
    row = stack.gw.db.get_proposal(made["proposal_id"], SUB)
    assert row["state"] != "pending" and not (row["result"] or {}).get("read_back_unchanged"), row


@pytest.mark.parametrize("late", [0, 1])
@pytest.mark.parametrize("then", ["", "fails"])
async def test_a_new_deck_whose_answer_was_unreadable_gets_each_card_once(
    stack: Stack, late: int, then: str
) -> None:
    await linked_user(stack)
    current_client.set(BROWSER_CLIENT)
    cards = [{"name": "Sol Ring", "quantity": 1}, {"name": "Cultivate", "quantity": 2}]
    made = await stack.gw.decks.propose_new_deck(SUB, name="New one", deck_format="commander", cards=cards)
    inner = stack.ark.transport.handler
    left = {"answer": 1, "late": late, "fails": int(bool(then))}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        out = inner(request)
        if request.method == "PATCH" and path.endswith("/modifyCards/v2/") and left["answer"]:
            left["answer"] = 0
            return httpx.Response(200, content=b"<html>ok</html>")
        if (
            request.method == "GET"
            and not left["answer"]
            and left["late"]
            and re.search(r"/decks/\d+/$", path)
        ):
            left["late"] -= 1
            return httpx.Response(200, json={**out.json(), "cards": []})
        if request.method == "GET" and not left["answer"] and left["fails"] and "/decks/" in path:
            left["fails"] = 0
            return httpx.Response(503, json={"detail": "down"})
        return out

    stack.ark.transport.handler = handler
    if then:
        with pytest.raises(DeckError) as said:
            await stack.gw.decks.apply(SUB, made["proposal_id"], via=decks_mod.REVIEW_PAGE)
        assert "its cards may have reached it" in str(said.value), said.value
    else:
        await stack.gw.decks.apply(SUB, made["proposal_id"], via=decks_mod.REVIEW_PAGE)
    (deck,) = [d for d in stack.ark.decks.values() if d.get("name") == "New one"]
    got = sorted((c["card"]["oracleCard"]["name"], c["quantity"]) for c in deck["cards"])
    assert got == [("Cultivate", 2), ("Sol Ring", 1)]


def _writes() -> set[str]:
    out: set[str] = set()
    for name in ("archidekt.py", "archidekt_account.py"):
        for fn in ast.walk(ast.parse((SRC / name).read_text("utf-8"))):
            if isinstance(fn, ast.AsyncFunctionDef) and re.search(
                r"""['"](POST|PUT|PATCH|DELETE)['"]""", ast.unparse(fn)
            ):
                out.add(fn.name)
    return out - {"login", "refresh"}


OWN_WRITES = {"set_visibility", "move_deck", "add_tag", "remove_tag", "press", "_send_categories", "_add_one"}
DECK_WRITES = {
    fn.name
    for fn in ast.walk(ast.parse((SRC / "decks.py").read_text("utf-8")))
    if isinstance(fn, ast.AsyncFunctionDef) and re.search(r"self\.client\.\w+", ast.unparse(fn))
    if {m for m in re.findall(r"self\.client\.(\w+)", ast.unparse(fn))} & _writes()
}
ON_SERVICE = {"add", "update", "remove", "set_quantity", "bulk_change"}
IN_PARTS = {
    ("collection.py", "bulk_change"): "says how many went and offers Undo",
    ("collection.py", "put_tag_back"): "gives back the entries that still miss the tag; the page says so "
    "and offers Undo for them",
    ("collection.py", "add"): "keeps what went in in its result; each caller says it",
    ("collection.py", "apply_changes"): "the proposal keeps how many were sent",
    ("collection.py", "_apply_tags"): "the proposal keeps how many were sent",
    ("collection_bulk.py", "_run"): "the import says the line it stopped at and carries on from there",
    ("collection_bulk.py", "stop_all_running"): "changes only the gateway's own list of imports",
    ("collection_bulk.py", "_restore_tags"): "tags that are there already are skipped on the next go",
    ("decks.py", "_apply_create"): "the proposal keeps the made deck and how many cards were sent",
    ("decks.py", "_apply_organise"): "the proposal keeps that the deck was written to",
    ("decks.py", "_delete_empty_categories"): "the proposal keeps how many were sent",
    ("deck_bulk.py", "decks_bulk"): "says how many went and which did not",
    ("actions.py", "_apply_purge"): "says how many rows were deleted first",
    ("account_lists.py", "apply"): "the proposal keeps how many were made",
}


LOOPS = (ast.For, ast.AsyncFor, ast.While, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


def _loops(source: str, name: str, writes: set[str]) -> set[tuple[str, str]]:
    out: set[tuple[str, str]] = set()

    def walk(node: ast.AST, fn: str, loop: bool) -> None:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            fn, loop = node.name, False
        loop = loop or isinstance(node, LOOPS)
        if loop and isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute | ast.Name):
            called = node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id
            on = ast.unparse(node.func.value) if isinstance(node.func, ast.Attribute) else ""
            if (
                called in writes
                or (called in ON_SERVICE and on.rpartition(".")[2] in ("self", "service"))
                or (called in DECK_WRITES and on.rpartition(".")[2] == "decks")
            ):
                out.add((name, fn))
        for child in ast.iter_child_nodes(node):
            walk(child, fn, loop)

    walk(ast.parse(source), "", False)
    return out


def test_every_change_made_in_parts_is_known() -> None:
    names = _writes() | OWN_WRITES
    found: set[tuple[str, str]] = set()
    for p in sorted(SRC.rglob("*.py")):
        if not p.name.startswith("archidekt"):
            found |= _loops(p.read_text("utf-8"), p.name, names)
    assert found == set(IN_PARTS), found ^ set(IN_PARTS)


def test_the_parts_check_finds_a_planted_one() -> None:
    planted = (
        "async def many(self, ids):\n    for i in ids:\n"
        "        await self._call(lambda t: self.client.delete_deck(t, i))\n"
    )
    assert _loops(planted, "planted.py", _writes()) == {("planted.py", "many")}
    helper = "async def many(self, ids):\n    for i in ids:\n        await self.decks.rename_folder(i)\n"
    short = "async def many(self, ids):\n    return [await self.decks.rename_folder(i) for i in ids]\n"
    for text in (helper, short):
        assert _loops(text, "planted.py", _writes()) == {("planted.py", "many")}, text
    once = planted.replace("    for i in ids:\n    ", "")
    assert _loops(once, "planted.py", _writes()) == set()
