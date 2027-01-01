from __future__ import annotations

import asyncio
import html
import re
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from mtg_gateway import decks as decks_module

from .conftest import Stack, stack_with
from .test_approval_modes import SHIPPED
from .test_decks_and_proxy import linked_user
from .test_folder_move_delete import _browser, _setup

stack_options = stack_with(SHIPPED)
NAV = {"Sec-Fetch-Mode": "navigate", "Sec-Fetch-Site": "same-origin"}
MAY = "It may have gone through; reload to see."


class Trouble:
    def __init__(self, stack: Stack) -> None:
        self.when = ""
        self.hit = ""
        self.changed = False
        self.orig = stack.ark.handle
        stack.gw.decks.client._http = httpx.AsyncClient(transport=httpx.MockTransport(self.handle))

    def arm(self, when: str) -> None:
        self.when, self.hit, self.changed = when, "", False

    def handle(self, rq: httpx.Request) -> httpx.Response:
        if self.when == "read_back" and self.changed:
            self.when, self.hit = "", "read_back"
            return httpx.Response(503, json={"detail": "x"})
        if self.when == "deck" and rq.method == "PATCH" and "/decks/42/" in rq.url.path:
            self.when, self.hit = "", "deck"
            self.orig(rq)
            raise httpx.ReadTimeout("x", request=rq)
        if self.when == "change" and rq.method != "GET":
            self.when, self.hit = "", "change"
            self.orig(rq)
            raise httpx.ReadTimeout("x", request=rq)
        if self.when == "refused" and rq.method != "GET":
            self.when, self.hit = "", "refused"
            return httpx.Response(429, json={"detail": "x"}, headers={"Retry-After": "60"})
        if self.when == "backup" and rq.method == "POST":
            self.when, self.hit = "", "backup"
            return httpx.Response(503, json={"detail": "x"})
        got = self.orig(rq)
        if rq.method == "PATCH" and "/decks/42/" in rq.url.path:
            self.changed = True
        return got


@pytest.fixture
async def here(stack: Stack, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(decks_module, "EDIT_REREAD_DELAY", 0.01)
    await linked_user(stack)
    ids = _setup(stack)
    b, csrf = await _browser(stack)
    try:
        yield ids, b, csrf, Trouble(stack)
    finally:
        await b.aclose()


def _folder(stack: Stack, fid: int) -> dict[str, Any]:
    return next(f for f in stack.ark.folders["alice"] if f["id"] == fid)


ACTIONS: dict[str, tuple[Callable[..., str], Callable[..., dict[str, Any]], Callable[..., bool]]] = {
    "new folder": (
        lambda ids: "/decks/api/folders",
        lambda ids: {"name": "Fresh"},
        lambda st, ids: any(f["name"] == "Fresh" for f in st.ark.folders["alice"]),
    ),
    "rename folder": (
        lambda ids: f"/decks/api/folders/{ids['archive']}/rename",
        lambda ids: {"name": "Attic"},
        lambda st, ids: _folder(st, ids["archive"])["name"] == "Attic",
    ),
    "move folder": (
        lambda ids: f"/decks/api/folders/{ids['archive']}/move",
        lambda ids: {"parent_id": ids["precons"]},
        lambda st, ids: _folder(st, ids["archive"]).get("parent") == ids["precons"],
    ),
    "move deck": (
        lambda ids: "/decks/api/decks/202/move",
        lambda ids: {"folder_id": ids["archive"]},
        lambda st, ids: st.ark.deck_folder.get(202) == ids["archive"],
    ),
    "delete deck": (
        lambda ids: "/decks/api/decks/202/delete",
        lambda ids: {"typed_name": "Loose deck"},
        lambda st, ids: 202 not in st.ark.decks,
    ),
}


@pytest.mark.parametrize("what", ACTIONS)
async def test_a_change_whose_answer_was_lost_may_have_gone_through(stack: Stack, here, what: str) -> None:
    ids, b, csrf, trouble = here
    url, body, done = ACTIONS[what]
    trouble.arm("change")
    r = await b.http.post(url(ids), json=body(ids), headers={"X-CSRF-Token": csrf})
    assert trouble.hit == "change" and done(stack, ids)
    told = r.json()["message"]
    assert not r.json()["ok"] and MAY in told, told
    assert ("The deck's snapshot is under History." in told) is (what == "delete deck"), told


@pytest.mark.parametrize("what", ACTIONS)
async def test_a_change_archidekt_refused_is_not_said_to_have_gone_through(
    stack: Stack, here, what: str
) -> None:
    ids, b, csrf, trouble = here
    url, body, done = ACTIONS[what]
    trouble.arm("refused")
    r = await b.http.post(url(ids), json=body(ids), headers={"X-CSRF-Token": csrf})
    assert trouble.hit == "refused" and not done(stack, ids)
    assert not r.json()["ok"] and "gone through" not in r.json()["message"], r.text


@pytest.mark.parametrize("when", ["deck", "read_back"])
async def test_a_deck_rename_that_was_sent_may_have_gone_through(stack: Stack, here, when: str) -> None:
    _ids, b, csrf, trouble = here
    trouble.arm(when)
    r = await b.http.post(
        "/decks/api/decks/42/rename", json={"name": "Renamed"}, headers={"X-CSRF-Token": csrf}
    )
    assert trouble.hit == when and stack.ark.decks[42]["name"] == "Renamed"
    assert r.json().get("ok") or MAY in r.json()["message"], r.text


async def _bulk(b, csrf: str, **fields: Any) -> str:
    r = await b.http.post("/decks/bulk", data={"csrf": csrf, **fields})
    page = (await b.http.get(r.headers["location"], headers=NAV)).text
    got = re.search(r"class='[^']*decks-bulk-notice[^>]*>(.*?)</(?:div|p)>", page, re.S)
    assert got, page[:500]
    return " ".join(re.sub(r"<[^>]+>", " ", html.unescape(got[1])).split())


async def test_a_deck_made_private_by_select_is_named_when_the_read_back_fails(stack: Stack, here) -> None:
    _ids, b, csrf, trouble = here
    name = stack.ark.decks[42]["name"]
    await stack.gw.decks.list_decks("user-1")
    trouble.arm("read_back")
    told = await _bulk(b, csrf, do="visibility", visibility="private", deck_id=["42", "202"])
    assert trouble.hit == "read_back" and stack.ark.decks[42]["private"] is True
    assert stack.ark.decks[202].get("private") is not True
    assert f"“{name}” was being sent when it stopped, so it may have gone through." in told, told


@pytest.mark.parametrize("way", ["menu", "select"])
async def test_no_backup_copy_names_no_proposal(stack: Stack, here, way: str) -> None:
    _ids, b, csrf, trouble = here
    before = dict(stack.ark.decks[42])
    trouble.arm("backup")
    if way == "menu":
        r = await b.http.post(
            "/decks/api/decks/42/rename", json={"name": "Renamed"}, headers={"X-CSRF-Token": csrf}
        )
        told = r.json()["message"]
    else:
        told = await _bulk(b, csrf, do="visibility", visibility="private", deck_id=["42"])
    assert trouble.hit == "backup"
    assert stack.ark.decks[42]["name"] == before["name"]
    assert stack.ark.decks[42].get("private") == before.get("private")
    assert "Nothing was changed. Try again once Archidekt answers" in told, told
    assert "pending" not in told and "proposal" not in told


@pytest.mark.parametrize("act", ["move", "visibility"])
async def test_select_tells_decks_that_were_there_already_apart(stack: Stack, here, act: str) -> None:
    ids, b, csrf, _trouble = here
    fields = {"folder_id": str(ids["archive"])} if act == "move" else {"visibility": "private"}
    one = await _bulk(b, csrf, do=act, **fields, deck_id=["42"])
    both = await _bulk(b, csrf, do=act, **fields, deck_id=["42", "202"])
    none = await _bulk(b, csrf, do=act, **fields, deck_id=["42", "202"])
    if act == "move":
        assert one == "1 deck moved to “Archive”."
        assert both == "1 deck moved to “Archive”. 1 deck was already there."
        assert none == "Nothing was changed: 2 decks were already there."
    else:
        assert one == "Visibility set on 1 deck."
        assert both == "Visibility set on 1 deck. 1 deck was private already."
        assert none == "Nothing was changed: 2 decks were private already."


async def test_select_names_a_deck_that_failed(stack: Stack, here) -> None:
    ids, b, csrf, _trouble = here
    await stack.gw.decks.list_decks("user-1")
    stack.ark.decks[202]["owner"] = stack.ark.decks[43]["owner"]
    told = await _bulk(b, csrf, do="move", folder_id=str(ids["archive"]), deck_id=["202"])
    assert "1 could not be changed: “Loose deck” (" in told and "202 (" not in told, told


async def test_a_delete_without_scripts_whose_answer_was_lost_says_the_deck_is_deleted(
    stack: Stack, here
) -> None:
    _ids, b, csrf, trouble = here
    trouble.arm("change")
    for _ in range(2):
        r = await b.http.post("/decks/202/delete", data={"csrf": csrf, "name": "Loose deck"})
        assert r.status_code == 303 and r.headers["location"] == "/decks?ok=deleted", r.text[:600]
    assert trouble.hit == "change" and 202 not in stack.ark.decks
    r = await b.http.post("/decks/909/delete", data={"csrf": csrf, "name": "Loose deck"})
    assert r.status_code == 404


@pytest.mark.parametrize("what", ["new folder", "rename folder", "delete deck"])
async def test_a_change_sent_again_gives_the_first_answer_and_acts_once(
    stack: Stack, here, what: str
) -> None:
    ids, b, csrf, _trouble = here
    make_url, make_body, _done = ACTIONS[what]
    url, body = make_url(ids), make_body(ids)
    sent = []
    handle = stack.gw.decks.client._http._transport.handler

    def counted(rq: httpx.Request) -> httpx.Response:
        if rq.method not in ("GET", "HEAD") and not re.search(
            r"/(login|token|refresh|snapshots)", rq.url.path
        ):
            sent.append(f"{rq.method} {rq.url.path}")
        return handle(rq)

    stack.gw.decks.client._http = httpx.AsyncClient(transport=httpx.MockTransport(counted))
    headers = {"X-CSRF-Token": csrf, "X-Save-Id": "a" * 32}
    first = await b.http.post(url, json=body, headers=headers)
    assert first.status_code == 200 and sent, first.text
    once = list(sent)
    for _ in range(3):
        again = await b.http.post(url, json=body, headers=headers)
        assert (again.status_code, again.json()) == (200, first.json())
    assert sent == once
    assert (await b.http.post(url, json=body, headers={"X-CSRF-Token": "0" * 32})).status_code == 403


async def _folder_form(b, csrf: str, name: str) -> dict[str, str]:
    ask = await b.http.post("/folders", data={"csrf": csrf, "action": "create", "name": name}, headers=NAV)
    assert ask.status_code == 200, ask.text
    return {
        **dict(re.findall(r"<input type='hidden' name='([^']+)' value='([^']*)'", ask.text)),
        "csrf": csrf,
        "confirmed": "1",
    }


@pytest.mark.parametrize("together", [False, True])
async def test_a_folder_form_without_scripts_sent_twice_makes_one_folder(
    stack: Stack, here, together: bool
) -> None:
    _ids, b, csrf, _trouble = here
    form = await _folder_form(b, csrf, "Twice")

    def send():
        return b.http.post("/folders", data=form, headers=NAV)

    got = await asyncio.gather(send(), send()) if together else [await send(), await send(), await send()]
    assert [r.status_code for r in got] == [303] * len(got), [r.text[-600:] for r in got]
    assert {r.headers["location"] for r in got} == {"/decks?ok=folder_created"}
    assert sum(f["name"] == "Twice" for f in stack.ark.folders["alice"]) == 1


async def test_a_folder_made_without_scripts_whose_answer_was_lost_says_so(stack: Stack, here) -> None:
    _ids, b, csrf, trouble = here
    form = await _folder_form(b, csrf, "Lost")
    trouble.arm("change")
    r = await b.http.post("/folders", data=form, headers=NAV)
    assert trouble.hit == "change" and r.status_code == 400
    assert "It may have gone through; look in My decks." in html.unescape(r.text)


@pytest.mark.parametrize("what", ["rename folder", "move folder", "move deck"])
async def test_a_second_change_to_the_same_says_nothing_was_changed(stack: Stack, here, what: str) -> None:
    ids, b, csrf, _trouble = here
    url, body, done = ACTIONS[what]
    first = await b.http.post(url(ids), json=body(ids), headers={"X-CSRF-Token": csrf})
    assert first.json()["ok"], first.text
    again = (await b.http.post(url(ids), json=body(ids), headers={"X-CSRF-Token": csrf})).json()
    assert not again["ok"]
    assert again["message"].startswith(("Nothing was changed: ", "Nothing was moved: "))
    assert done(stack, ids)
