from __future__ import annotations

import html
import json
import re

import httpx
import pytest

from mtg_gateway import collection

from .conftest import COLLECTION, Stack, stack_with
from .fake_archidekt import PRINTINGS
from .test_binder_prices import Clock
from .test_binder_release3 import _poll, _seed, _tags
from .test_browse_collection import NAV, api, linked

stack_options = stack_with(COLLECTION)
SUB = "user-1"
SLD_SOL = {"name": "Sol Ring", "set": "sld", "collector_number": "1074", "finish": "etched"}
OWN_LIMIT = "Your account has used up its Archidekt allowance for the last 10 minutes"
UNREACHABLE = "can't be reached right now"


def _rows(stack: Stack) -> dict[int, dict]:
    return stack.ark.collections.setdefault("alice", {})


def _sel(stack: Stack, ids: list[int]) -> list[str]:
    return [f"{i}:{_rows(stack)[i]['quantity']} {_rows(stack)[i]['card']['oracleCard']['name']}" for i in ids]


def _refuse(stack: Stack, monkeypatch, after: int | None) -> dict[str, int | None]:
    real, left = stack.gw.decks.budget_refusal, {"n": after}

    def refusal(sub: str) -> str | None:
        if left["n"] is None:
            return real(sub)
        if left["n"] <= 0:
            return "Your account has used its Archidekt actions for now."
        left["n"] -= 1
        return None

    monkeypatch.setattr(stack.gw.decks, "budget_refusal", refusal)
    return left


async def _bulk(b, csrf: str, sel: list[str], **data) -> str:
    r = await b.http.post("/collection", data={"csrf": csrf, "action": "bulk", "sel": sel, **data})
    assert r.status_code == 303, r.text
    return html.unescape((await b.http.get(r.headers["location"], headers=NAV)).text)


def _left(page: str) -> list[str]:
    m = re.search(r"data-left='(\[.*?\])'", page)
    return json.loads(m.group(1)) if m else []


def _undo(page: str) -> str:
    return re.search(r"name='token' value='([A-Za-z0-9_-]+)'", page).group(1)


async def _restore(b, csrf: str, token: str) -> str:
    r = await b.http.post("/collection", data={"csrf": csrf, "action": "bulk_restore", "token": token})
    assert r.status_code == 303, r.text
    return html.unescape((await b.http.get(r.headers["location"], headers=NAV)).text)


async def test_cards_a_stopped_change_did_not_reach_stay_picked(stack: Stack, monkeypatch) -> None:
    b = await linked(stack)
    try:
        ids = _seed(stack, 6)
        csrf = await b.csrf("/collection")
        sel = _sel(stack, ids)
        left = _refuse(stack, monkeypatch, None)
        left["n"] = 7
        r = await b.http.post(
            "/collection",
            data={"csrf": csrf, "action": "bulk", "do": "condition", "condition": "DMG", "sel": sel},
        )
        left["n"] = None
        page = html.unescape((await b.http.get(r.headers["location"], headers=NAV)).text)
        done = [i for i in ids if _rows(stack)[i]["condition"] == 5]
        assert 0 < len(done) < 6 and "then it stopped" in page
        assert _left(page) == sel[len(done) :]
        left["n"] = 0
        r = await b.http.post(
            "/collection", data={"csrf": csrf, "action": "bulk", "do": "remove", "sel": sel[4:]}
        )
        left["n"] = None
        page = html.unescape((await b.http.get(r.headers["location"], headers=NAV)).text)
        assert _left(page) == sel[4:] and len(_rows(stack)) == 6
    finally:
        await b.aclose()


async def test_the_gateways_own_limit_is_not_told_as_archidekt_being_away(stack: Stack, monkeypatch) -> None:
    b = await linked(stack)
    try:
        ids = _seed(stack, 2)
        csrf = await b.csrf("/collection")
        await b.http.get("/collection", headers=NAV)
        name = _rows(stack)[ids[0]]["card"]["oracleCard"]["name"]
        left = _refuse(stack, monkeypatch, None)
        for how in ("inc", "bulk", "export"):
            left["n"] = 0
            if how == "export":
                r = await b.http.get("/collection/export.csv", headers=NAV)
            else:
                r = await b.http.post(
                    "/collection",
                    data={
                        "csrf": csrf,
                        "action": how,
                        "id": str(ids[0]),
                        "name": name,
                        "do": "condition",
                        "condition": "LP",
                        "sel": _sel(stack, ids),
                    },
                )
            left["n"] = None
            assert r.status_code == 303, (how, r.text)
            page = html.unescape((await b.http.get(r.headers["location"], headers=NAV)).text)
            assert OWN_LIMIT in page and UNREACHABLE not in page, how
        left["n"] = 0
        r = await api(b, "POST", f"/collection/api/rows/{ids[0]}", {"delta": 1, "name": name}, csrf=csrf)
        left["n"] = None
        assert r.json()["busy_text"].startswith(OWN_LIMIT) and "deck" not in r.json()["busy_text"]
    finally:
        await b.aclose()


def _silent_after_delete(stack: Stack, victim: int, *, takes: bool) -> dict[str, bool]:
    real, state = stack.ark.transport.handler, {"down": False, "hit": False}

    async def handler(req: httpx.Request) -> httpx.Response:
        if state["down"] and "collection" in req.url.path:
            return httpx.Response(503, json={"detail": "down"})
        if not state["hit"] and req.method != "GET" and "/collection/" in req.url.path:
            if str(victim) in (req.content or b"").decode() + req.url.path:
                state["hit"] = state["down"] = True
                if takes:
                    real(req)
                raise httpx.ReadTimeout("no answer", request=req)
        return real(req)

    stack.ark.transport.handler = handler
    return state


async def test_undo_knows_the_card_whose_removal_got_no_answer(stack: Stack) -> None:
    b = await linked(stack)
    real = stack.ark.transport.handler
    try:
        for takes in (True, False):
            stack.ark.collections["alice"] = {}
            tag = _tags(stack, f"trade{takes}")
            ids = _seed(stack, 3, tags=list(tag.values()), price=2.5)
            before = {i: dict(_rows(stack)[i]) for i in ids}
            csrf = await b.csrf("/collection")
            stack.gw.collection._on_write(SUB, "")
            sel = _sel(stack, ids)
            state = _silent_after_delete(stack, ids[1], takes=takes)
            r = await b.http.post(
                "/collection", data={"csrf": csrf, "action": "bulk", "do": "remove", "sel": sel}
            )
            assert state["hit"], "the delete was never sent"
            state["down"] = False
            page = html.unescape((await b.http.get(r.headers["location"], headers=NAV)).text)
            assert sorted(_rows(stack)) == (ids[2:] if takes else ids[1:]), takes
            page = await _restore(b, csrf, _undo(page))
            want = sorted((r["quantity"], r["card"]["id"], r["purchasePrice"]) for r in before.values())
            have = sorted((r["quantity"], r["card"]["id"], r["purchasePrice"]) for r in _rows(stack).values())
            assert have == want, (takes, page[page.find("col-notes") :][:600])
            assert all(r["tags"] for r in _rows(stack).values())
            assert ("never left your binder" in page) is not takes
            stack.ark.transport.handler = real
    finally:
        stack.ark.transport.handler = real
        await b.aclose()


async def test_an_import_goes_on_past_a_line_archidekt_refuses(stack: Stack, monkeypatch) -> None:
    monkeypatch.setattr(collection, "IMPORT_PAUSE_POLL", 0.02)
    b = await linked(stack)
    real = stack.ark.transport.handler

    def handler(req: httpx.Request) -> httpx.Response:
        if "cards" in req.url.path and "Grizzly" in str(req.url):
            return httpx.Response(400, json={"detail": "no"})
        return real(req)

    stack.ark.transport.handler = handler
    try:
        csrf = await b.csrf("/collection")
        text = "Quantity,Name\n1,Sol Ring\n1,Grizzly Bears\n2,Cultivate\n"
        r = await b.http.post("/collection", data={"csrf": csrf, "action": "import", "text": text})
        jid = r.headers["location"].split("=", 1)[1]
        end = await _poll(b, f"/collection/api/import/{jid}", ("done", "failed"))
        assert end["state"] == "done", end
        page = html.unescape((await b.http.get(end["next"], headers=NAV)).text)
        assert "Imported 3 cards into your binder." in page
        assert "Not imported, because Archidekt did not take them: line 3 (Grizzly Bears)." in page
        assert sorted(r["quantity"] for r in _rows(stack).values()) == [1, 2]
    finally:
        stack.ark.transport.handler = real
        await b.aclose()


async def test_a_change_made_while_the_binder_is_read_counts_in_the_price_order(
    stack: Stack, monkeypatch
) -> None:
    clock = Clock(monkeypatch)
    b = await linked(stack)
    svc = stack.gw.collection
    try:
        ids = _seed(stack, 4)
        await b.http.get("/collection", headers=NAV)
        real, turn = svc.client.collection_page, {"n": 0}

        async def slow(token, uid, **kw):
            body = json.loads(json.dumps(await real(token, uid, **kw)))
            if kw.get("page_size") == collection.BINDER_PAGE_SIZE and not kw.get("card_name"):
                turn["n"] += 1
                if turn["n"] == 1:
                    await svc.set_quantity(SUB, ids[0], 9, name=_name(stack, ids[0]))
                    await svc.remove(SUB, ids[1], name=_name(stack, ids[1]))
                if turn["n"] == 2:
                    await svc.set_quantity(SUB, ids[2], 7, name=_name(stack, ids[2]))
                    await svc.update(SUB, ids[2], {"condition": "LP"}, name=_name(stack, ids[2]))
                    await svc.add(SUB, [{"name": "Arcane Signet", "quantity": 5}], source="manual")
            return body

        monkeypatch.setattr(svc.client, "collection_page", slow)
        assert await stack.gw.prices.first_read(SUB) and clock.day
        want = {i: r["quantity"] for i, r in _rows(stack).items()}
        got = {r["id"]: r for r in svc.binder.listing(SUB, limit=99)["rows"]}
        assert {i: r["quantity"] for i, r in got.items()} == want
        assert got[ids[2]]["condition"] == "LP" and turn["n"] > 1
    finally:
        await b.aclose()


def _name(stack: Stack, rid: int) -> str:
    return _rows(stack)[rid]["card"]["oracleCard"]["name"]


async def test_imported_cards_have_their_picture_and_set_in_the_price_order(
    stack: Stack, monkeypatch
) -> None:
    Clock(monkeypatch)
    for p in PRINTINGS:
        monkeypatch.setitem(p["edition"], "editionname", f"The {p['edition']['editioncode']} set")
    monkeypatch.setattr(collection, "IMPORT_PAUSE_POLL", 0.02)
    known = {p["id"]: {k: v for k, v in p.items() if k != "options"} for p in PRINTINGS}
    printing = stack.ark.printing
    monkeypatch.setattr(stack.ark, "printing", lambda pk: known.get(pk) or printing(pk))
    b = await linked(stack)
    try:
        old = _seed(stack, 1)
        await b.http.get("/collection", headers=NAV)
        assert await stack.gw.prices.first_read(SUB)
        csrf = await b.csrf("/collection")
        text = "1 Swamp (M21) 267\n1 Sol Ring (CMR) 472\n"
        r = await b.http.post("/collection", data={"csrf": csrf, "action": "import", "text": text})
        jid = r.headers["location"].split("=", 1)[1]
        end = await _poll(b, f"/collection/api/import/{jid}", ("done", "failed"))
        assert end["state"] == "done", end
        rows = stack.gw.collection.binder.listing(SUB, limit=99)["rows"]
        full = {i: r["card"] for i, r in _rows(stack).items()}
        assert len(rows) == 3
        for r in (r for r in rows if r["id"] not in old):
            assert r["scryfall_id"] == full[r["id"]]["uid"] and r["image_small"], r
            assert r["set_name"] == full[r["id"]]["edition"]["editionname"], r
        r = await api(b, "POST", "/collection/api/add", {"items": [SLD_SOL]}, csrf=csrf)
        assert r.json()["ok"], r.text
        shown = (await b.http.get("/collection/api/rows?sort=price&view=list")).json()["html"]
        mine = shown[shown.index("data-set='SLD 1074'") :]
        assert "data-setname='The sld set'" in mine[: mine.index("</li>")]
    finally:
        await b.aclose()


async def test_an_add_in_a_finish_the_printing_lacks_takes_one_it_has(stack: Stack) -> None:
    b = await linked(stack)
    try:
        csrf = await b.csrf("/collection")
        body = {"items": [{"name": "Swamp", "set": "m21", "collector_number": "267", "finish": "etched"}]}
        r = (await api(b, "POST", "/collection/api/add", body, csrf=csrf)).json()
        card = r["added"][0]
        assert [x["modifier"] for x in _rows(stack).values()] == ["Normal"]
        assert card["finish"] == "nonfoil" and card["asked_finish"] == "etched"
        assert "Not saved as Etched" in r["finish_note"] and "one other finish only" not in r["finish_note"]
    finally:
        await b.aclose()


async def test_a_price_and_tags_left_out_on_an_owned_entry_are_told(stack: Stack) -> None:
    b = await linked(stack)
    try:
        ids = _seed(stack, 2)
        rows, csrf = _rows(stack), await b.csrf("/collection")
        gone = rows[ids[0]]
        gone["purchasePrice"] = 4.5
        page = await _bulk(b, csrf, _sel(stack, ids[:1]), do="remove")
        assert ids[0] not in rows
        token = _undo(page)
        stack.ark.next_coll_id += 1
        rows[stack.ark.next_coll_id] = {
            **gone,
            "id": stack.ark.next_coll_id,
            "tags": [],
            "purchasePrice": None,
        }
        page = await _restore(b, csrf, token)
        name = gone["card"]["oracleCard"]["name"]
        assert collection.not_back_text(name) in page, page[-1500:]
    finally:
        await b.aclose()


async def test_a_wrong_card_is_counted_from_one_and_a_long_list_is_told_in_a_sentence(stack: Stack) -> None:
    b = await linked(stack)
    try:
        r = await api(b, "POST", "/collection/api/add", {"items": [{"name": "Sol Ring", "finish": "gold"}]})
        assert r.json()["message"].startswith("Card 1: finish must be one of")
        most = collection.MAX_ITEMS_PER_CALL
        r = await api(b, "POST", "/collection/api/add", {"items": [{"name": "Sol Ring"}] * (most + 1)})
        assert r.json()["message"] == (
            f"This list has {most + 1} cards, and at most {most} can be sent at a time. "
            "Send it in smaller parts."
        )
    finally:
        await b.aclose()


async def test_an_add_that_stopped_names_the_cards_that_went_in(stack: Stack, monkeypatch) -> None:
    b = await linked(stack)
    try:
        cards = [{"name": n, "quantity": 2} for n in ("Sol Ring", "Opt", "Forest")]
        left = _refuse(stack, monkeypatch, None)
        for n in range(1, 30):
            left["n"] = n
            r = await api(b, "POST", "/collection/api/add", {"items": cards, "source": "scan"})
            left["n"] = None
            if not r.json()["ok"] and r.json().get("added"):
                break
        got = r.json()
        assert not got["ok"] and 0 < len(got["added"]) < 3, got
        assert [(a["index"], a["added_quantity"]) for a in got["added"]] == [
            (i, 2) for i in range(len(got["added"]))
        ]
    finally:
        await b.aclose()


async def test_an_add_whose_answer_got_lost_says_that_it_may_be_in(stack: Stack) -> None:
    b = await linked(stack)
    real, down = stack.ark.transport.handler, {"on": False}

    async def handler(request: httpx.Request) -> httpx.Response:
        if down["on"]:
            raise httpx.ConnectError("down")
        answer = real(request)
        if request.method == "POST" and "collection" in request.url.path:
            down["on"] = True
            raise httpx.ReadTimeout("lost")
        return answer

    try:
        csrf = await b.csrf("/collection")
        stack.ark.transport.handler = handler
        r = await b.http.post(
            "/collection", data={"csrf": csrf, "action": "add", "name": "Sol Ring", "quantity": "2"}
        )
        stack.ark.transport.handler = real
        assert down["on"] and [row["quantity"] for row in _rows(stack).values()] == [2]
        page = html.unescape((await b.http.get(r.headers["location"], headers=NAV)).text)
        assert "“Sol Ring” was being sent when it stopped, so it may be in your binder already" in page
    finally:
        stack.ark.transport.handler = real
        await b.aclose()


@pytest.mark.parametrize(
    ("columns", "cells", "said"),
    [
        ("Tags,Price Paid", '"trade,rare",3.50', "The tags and price paid of 2 lines in the file were not"),
        ("Labels,Purchase Price", "trade,", "The tags of 2 lines in the file were not imported. Set them in"),
        ("Tags,Price Paid", ",3.50", "The price paid of 2 lines in the file was not imported. Set it in"),
        ("Tags,Price Paid", ",", ""),
    ],
)
async def test_an_import_tells_that_tags_and_price_paid_stay_behind(
    stack: Stack, columns: str, cells: str, said: str
) -> None:
    from .test_browse_collection import import_list

    b = await linked(stack)
    try:
        _seed(stack, 1)
        text = f"Quantity,Name,{columns}\n1,Sol Ring,{cells}\n1,Opt,{cells}\n1,Forest,,\n"
        csrf = await b.csrf("/collection")
        r = await import_list(b, {"csrf": csrf, "action": "import", "text": text})
        page = (await b.http.get(r.headers["location"])).text
        assert "Imported 3 cards into your binder." in page
        assert said in page if said else "in the file w" not in page
    finally:
        await b.aclose()
