from __future__ import annotations

import html
import json

import httpx
import pytest

from mtg_gateway import collection

from .conftest import COLLECTION, stack_with
from .test_binder_release3 import _browser_apply, _poll, _seed
from .test_browse_collection import NAV, api, linked
from .test_fixall_G5_binder import _left, _name, _restore, _rows, _sel, _silent_after_delete, _undo

stack_options = stack_with(COLLECTION)


async def _press(b, csrf, sel):
    r = await b.http.post("/collection", data={"csrf": csrf, "action": "bulk", "do": "remove", "sel": sel})
    return html.unescape((await b.http.get(r.headers["location"], headers=NAV)).text)


def _copies(stack):
    return sum(r["quantity"] for r in _rows(stack).values())


async def _lost_removal(b, stack, csrf, ids):
    state = _silent_after_delete(stack, ids[1], takes=False)
    page = await _press(b, csrf, _sel(stack, ids))
    state["down"] = False
    return page


@pytest.mark.parametrize("second_lost", [False, True])
async def test_two_undos_never_bring_a_card_back_twice(stack, second_lost):
    b = await linked(stack)
    real = stack.ark.transport.handler
    try:
        ids = _seed(stack, 3)
        csrf = await b.csrf("/collection")
        before = _copies(stack)
        page = await _lost_removal(b, stack, csrf, ids)
        first, left = _undo(page), _left(page)
        if second_lost:
            stack.ark.transport.handler = real
            state = _silent_after_delete(stack, ids[1], takes=True)
        page = await _press(b, csrf, left)
        if second_lost:
            state["down"] = False
        second = _undo(page)
        await _restore(b, csrf, second)
        await _restore(b, csrf, first)
        assert _copies(stack) == before
    finally:
        stack.ark.transport.handler = real
        await b.aclose()


async def test_undo_leaves_a_card_alone_that_was_taken_out_by_itself(stack):
    b = await linked(stack)
    real = stack.ark.transport.handler
    try:
        ids = _seed(stack, 3)
        csrf = await b.csrf("/collection")
        name, before = _name(stack, ids[1]), _copies(stack)
        page = await _lost_removal(b, stack, csrf, ids)
        r = await b.http.request(
            "DELETE",
            f"/collection/api/rows/{ids[1]}?name={name}",
            headers={"X-CSRF-Token": csrf, "Sec-Fetch-Site": "same-origin"},
        )
        out = r.json()["removed"]
        await _restore(b, csrf, _undo(page))
        assert _copies(stack) == before - out["quantity"]
        back = {"name": name, "quantity": out["quantity"], "finish": out["finish"]}
        r = await api(b, "POST", "/collection/api/add", {"items": [back], "source": "manual"}, csrf=csrf)
        assert r.json()["ok"] and _copies(stack) == before
    finally:
        stack.ark.transport.handler = real
        await b.aclose()


async def test_undo_names_a_card_archidekt_refuses_and_can_try_again(stack):
    b = await linked(stack)
    real = stack.ark.transport.handler
    try:
        ids = _seed(stack, 3)
        csrf = await b.csrf("/collection")
        name, before = _name(stack, ids[1]), _copies(stack)
        refused = _rows(stack)[ids[1]]["card"]["id"]
        page = await _press(b, csrf, _sel(stack, ids))

        def handler(req):
            if req.method == "POST" and "/collection/" in req.url.path:
                if json.loads(req.content or b"{}").get("card") == refused:
                    return httpx.Response(400, json={"detail": "no"})
            return real(req)

        stack.ark.transport.handler = handler
        page = await _restore(b, csrf, _undo(page))
        assert f"1 could not be put back: {name} (" in page and "Undo tries again." in page
        stack.ark.transport.handler = real
        page = await _restore(b, csrf, _undo(page))
        assert "1 card is back in your binder." in page and _copies(stack) == before
    finally:
        stack.ark.transport.handler = real
        await b.aclose()


async def test_an_import_stops_when_the_binder_itself_cannot_be_read(stack, monkeypatch):
    monkeypatch.setattr(collection, "IMPORT_PAUSE_POLL", 0.02)
    b = await linked(stack)
    real = stack.ark.transport.handler

    def handler(req):
        if req.method == "GET" and "/collection/" in req.url.path:
            return httpx.Response(422, json={"detail": "no"})
        return real(req)

    try:
        csrf = await b.csrf("/collection")
        stack.ark.transport.handler = handler
        text = "Quantity,Name\n1,Sol Ring\n2,Cultivate\n3,Arcane Signet\n"
        r = await b.http.post("/collection", data={"csrf": csrf, "action": "import", "text": text})
        jid = r.headers["location"].split("=", 1)[1]
        end = await _poll(b, f"/collection/api/import/{jid}", ("done", "failed"))
        assert end["state"] == "failed"
    finally:
        stack.ark.transport.handler = real
        await b.aclose()


async def test_an_old_undo_leaves_a_binder_alone_that_was_cleared_and_brought_back(stack):
    b = await linked(stack)
    real = stack.ark.transport.handler
    try:
        ids = _seed(stack, 3)
        csrf = await b.csrf("/collection")
        name = _name(stack, ids[1])
        page = await _lost_removal(b, stack, csrf, ids)
        r = await b.http.post("/collection", data={"csrf": csrf, "action": "clear"})
        done = await _browser_apply(stack.h, r.headers["location"].rsplit("/", 1)[1])
        assert done["state"] == "applied" and not _rows(stack), done
        await _restore(b, csrf, _undo(page))
        assert len(_rows(stack)) == 1 and name not in {_name(stack, i) for i in _rows(stack)}
    finally:
        stack.ark.transport.handler = real
        await b.aclose()
