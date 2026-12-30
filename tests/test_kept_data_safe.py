from __future__ import annotations

import asyncio
import copy
import html
import inspect
import json
import re
import time

import httpx
import pytest
from starlette.responses import JSONResponse, Response

from mtg_gateway import cardquery, collection, modes, saves
from mtg_gateway.decklist import parse_decklist
from mtg_gateway.decks import DeckError, category_settings, deck_to_archidekt_text

from .conftest import Stack, stack_with
from .test_account_actions import _browser_apply
from .test_binder_release3 import _poll
from .test_browse_collection import NAV, linked
from .test_deck_extras import _member
from .test_decks_and_proxy import Browser, call, linked_user, structured
from .test_lists_page import WHO, _notice, _post
from .test_lists_page import _seed as _seed_lists
from .test_packages import _new_package
from .test_saves import _request
from .test_watchlist import TOKEN, _options
from .track_a_helpers import apply_any

stack_options = stack_with(_options(ntfy_url="https://ntfy.test", ntfy_token=TOKEN))
MB = 1024 * 1024
SOL, OTHER = 9003, 5011


def _put(stack: Stack, pid: int = SOL, quantity: int = 2, **body) -> int:
    ark = stack.ark
    ark.next_coll_id += 1
    row = ark._collection_row(
        ark.next_coll_id, copy.deepcopy(ark.printing(pid)), {"quantity": quantity, **body}
    )
    ark.collections.setdefault("alice", {})[row["id"]] = row
    return row["id"]


def _tag(stack: Stack, tid: int, name: str) -> int:
    lists = stack.ark.collection_tag_lists.setdefault("alice", {})
    lists[tid] = {"id": tid, "name": name, "color": "#336699"}
    return tid


def _lose(stack: Stack, how: str, times: int = 1) -> None:
    real = stack.ark.transport.handler
    left = {"n": times}

    async def handler(req: httpx.Request) -> httpx.Response:
        resp = real(req)
        if inspect.isawaitable(resp):
            resp = await resp
        if req.method != "GET" and "/collection/" in req.url.path and left["n"]:
            left["n"] -= 1
            if how == "timeout":
                raise httpx.ReadTimeout("no answer", request=req)
            return httpx.Response(502, text="bad gateway")
        return resp

    stack.ark.transport.handler = handler


async def _send(b, method: str, path: str, body: dict | None = None, **headers: str) -> httpx.Response:
    return await b.http.request(
        method,
        path,
        content=json.dumps(body) if body is not None else None,
        headers={
            "Content-Type": "application/json",
            "X-CSRF-Token": await b.csrf("/collection"),
            **{k.replace("_", "-"): v for k, v in headers.items()},
        },
    )


@pytest.fixture
async def binder(stack: Stack):
    b = await linked(stack)
    try:
        yield b
    finally:
        await b.aclose()


@pytest.mark.parametrize("how", ["timeout", "bad gateway"])
async def test_a_binder_change_whose_answer_got_lost_is_read_back(binder, stack: Stack, how: str) -> None:
    rid = _put(stack)
    rows = stack.ark.collections["alice"]
    name = rows[rid]["card"]["oracleCard"]["name"]
    _lose(stack, how)
    r = await _send(binder, "POST", f"/collection/api/rows/{rid}", {"delta": 1, "name": name})
    assert r.status_code == 200 and r.json()["row"]["quantity"] == 3, r.text
    assert rows[rid]["quantity"] == 3
    _lose(stack, how)
    r = await _send(binder, "POST", f"/collection/api/rows/{rid}", {"purchase_price": 4.5, "name": name})
    assert r.status_code == 200 and float(r.json()["row"]["purchase_price"]) == 4.5, r.text
    _lose(stack, how)
    r = await _send(binder, "DELETE", f"/collection/api/rows/{rid}?name={name}")
    assert r.status_code == 200 and r.json()["removed"]["quantity"] == 3, r.text
    assert rid not in rows


async def test_a_binder_change_with_the_same_number_is_made_once(binder, stack: Stack) -> None:
    rid = _put(stack)
    rows = stack.ark.collections["alice"]
    path = f"/collection/api/rows/{rid}"
    first = await _send(binder, "POST", path, {"delta": 1}, X_Save_Id="a1")
    again = await _send(binder, "POST", path, {"delta": 1}, X_Save_Id="a1", X_Save_Sent_Ago="1000")
    assert first.json() == again.json() and rows[rid]["quantity"] == 3, again.text
    own = await _send(binder, "POST", path, {"delta": 1}, X_Save_Id="a2")
    assert own.json()["row"]["quantity"] == 4 and rows[rid]["quantity"] == 4
    gone = await _send(binder, "DELETE", path, X_Save_Id="a3")
    twice = await _send(binder, "DELETE", path, X_Save_Id="a3")
    assert gone.status_code == twice.status_code == 200 and gone.json() == twice.json(), twice.text


async def test_a_number_from_before_the_start_of_the_gateway_is_not_saved_again(binder, stack: Stack) -> None:
    rid = _put(stack)
    r = await _send(
        binder,
        "POST",
        f"/collection/api/rows/{rid}",
        {"delta": 1},
        X_Save_Id="a1",
        X_Save_Sent_Ago="999999999",
    )
    assert r.status_code == 409 and r.json()["message"] == saves.NOT_KNOWN, r.text
    assert stack.ark.collections["alice"][rid]["quantity"] == 2


async def test_a_number_the_gateway_no_longer_keeps_is_not_saved_again(monkeypatch) -> None:
    monkeypatch.setattr(saves, "KEEP_ANSWERS", 2)
    answers, made = saves.Answers(), []

    async def stream():
        yield b""

    async def send(save_id: str, ago: str = "") -> Response:
        request = _request(save_id)
        request.stream = stream
        request.headers.update({"X-Save-Sent-Ago": ago} if ago else {})

        async def work() -> Response:
            made.append(save_id)
            return JSONResponse({"ok": True})

        return await answers.once("user-1", request, work)

    answers.started -= 60
    for save_id in ("a1", "a2", "a3", "a4"):
        await send(save_id)
    assert (await send("a1", "30000")).status_code == 409 and made == ["a1", "a2", "a3", "a4"]
    assert (await send("a4", "30000")).status_code == 200 and made == ["a1", "a2", "a3", "a4"]
    assert (await send("a5")).status_code == 200 and made[-1] == "a5"


@pytest.mark.parametrize("save_id", ["", "a1"], ids=["without a number", "with a number"])
async def test_a_body_that_is_too_large_is_not_read_to_its_end(binder, save_id: str) -> None:
    csrf = await binder.csrf("/collection")
    taken = 0

    async def body():
        nonlocal taken
        for _ in range(16):
            taken += 1
            yield b" " * MB

    headers = {"X-CSRF-Token": csrf, "Content-Type": "application/json"}
    if save_id:
        headers["X-Save-Id"] = save_id
    r = await binder.http.post("/collection/api/add", content=body(), headers=headers)
    assert r.status_code == 413 and taken <= 3, (r.status_code, taken)


async def test_an_entry_put_back_beside_an_equal_one_says_what_is_not_back(binder, stack: Stack) -> None:
    trade, plain = _tag(stack, 301, "trade"), _tag(stack, 302, "plain")
    stays = _put(stack, tags=[trade], purchasePrice=3.5)
    goes = _put(stack, quantity=1, tags=[plain], purchasePrice=9.0)
    rows = stack.ark.collections["alice"]
    name = rows[goes]["card"]["oracleCard"]["name"]
    csrf = await binder.csrf("/collection")
    r = await binder.http.post(
        "/collection", data={"csrf": csrf, "action": "bulk", "do": "remove", "sel": f"{goes} {name}"}
    )
    page = (await binder.http.get(r.headers["location"], headers=NAV)).text
    token = re.search(r"name='token' value='([A-Za-z0-9_-]+)'", page).group(1)
    r = await binder.http.post("/collection", data={"csrf": csrf, "action": "bulk_restore", "token": token})
    page = html.unescape((await binder.http.get(r.headers["location"], headers=NAV)).text)
    assert f"the tags or price of these copies are not back: {name}." in page
    assert list(rows) == [stays]
    row = rows[stays]
    assert (row["quantity"], row["tags"], row["purchasePrice"]) == (3, [trade], 3.5)


async def test_a_tag_on_some_cards_is_told_as_a_tag(binder, stack: Stack) -> None:
    _tag(stack, 301, "trade")
    rid = _put(stack)
    name = stack.ark.collections["alice"][rid]["card"]["oracleCard"]["name"]
    r = await binder.http.post(
        "/collection",
        data={
            "csrf": await binder.csrf("/collection"),
            "action": "bulk",
            "do": "addtag",
            "tags": "trade",
            "sel": f"{rid} {name}",
        },
    )
    page = (await binder.http.get(r.headers["location"], headers=NAV)).text
    assert "Tag added on 1 card." in page


async def _change(h, token: str, *more: dict, **change) -> dict:
    p = structured(
        await call(h, token, "propose_deck_changes", {"deck_id": "42", "changes": [change, *more]})
    )
    assert p["ok"], p
    done = await apply_any(h, token, p["proposal_id"])
    assert done["ok"], done
    return {**done, "pid": p["proposal_id"]}


def _named(stack: Stack, name: str) -> list[dict]:
    return [c for c in stack.ark.decks[42]["cards"] if c["card"]["oracleCard"]["name"] == name]


async def test_a_restore_keeps_the_note_of_a_card_it_moves(stack: Stack) -> None:
    token = await linked_user(stack)
    _named(stack, "Harmonize")[0]["notes"] = "signed by the artist"
    done = await _change(stack.h, token, action="set_category", card_name="Harmonize", category="Draw")
    r = structured(
        await call(stack.h, token, "propose_restore_snapshot", {"snapshot_id": done["snapshot_id"]})
    )
    assert (await apply_any(stack.h, token, r["proposal_id"]))["ok"]
    (row,) = _named(stack, "Harmonize")
    assert row["notes"] == "signed by the artist" and row["categories"] != ["Draw"]


async def test_a_restore_that_can_not_bring_a_note_back_names_it(stack: Stack) -> None:
    token = await linked_user(stack)
    _named(stack, "Harmonize")[0]["notes"] = "signed by the artist"
    done = await _change(stack.h, token, action="remove", card_name="Harmonize")
    r = structured(
        await call(stack.h, token, "propose_restore_snapshot", {"snapshot_id": done["snapshot_id"]})
    )
    said = [row["text"] for row in r["rows"] if row.get("kind") == "card_note"]
    assert len(said) == 1 and "Harmonize" in said[0] and "note" in said[0], r["rows"]
    decks, sub = stack.gw.decks, stack.h.idp.user["sub"]
    out = await decks.apply(sub, r["proposal_id"], via="browser")
    assert out["state"] == "applied" and out["result"]["verified"] is True, out
    assert len(out["result"]["not_back"]) == 1 and "Harmonize" in out["result"]["not_back"][0]
    b = Browser(stack.h)
    await b.login()
    page = (await b.http.get(f"/proposals/{r['proposal_id']}")).text.split("Technical details")[0]
    assert "Not saved exactly as listed" in page and "write card notes." in page and ".." not in page


async def test_an_undo_leaves_two_rows_of_one_card_as_they_are(stack: Stack) -> None:
    token = await linked_user(stack)
    first = _named(stack, "Forest")[0]
    first["quantity"], first["label"] = 10, "Have,#37d67a"
    second = {**copy.deepcopy(first), "id": 1999, "quantity": 5, "label": "Buy,#ff0000", "customCmc": 3}
    stack.ark.decks[42]["cards"].append(second)
    before = copy.deepcopy(_named(stack, "Forest"))
    done = await _change(stack.h, token, action="add", card_name="Arcane Signet", quantity=1)
    sub, decks = stack.h.idp.user["sub"], stack.gw.decks
    row = decks.db.get_proposal(done["pid"], sub)
    look = await decks.undo_preview(
        sub, row["snapshot_id"], applied=[done["pid"]], after_at=int(row["applied_at"])
    )
    undone = await decks.undo(
        sub, row["snapshot_id"], seen=look["fingerprint"], applied=[done["pid"]], via="app"
    )
    assert undone["state"] == "applied", undone
    keep = ("quantity", "label", "customCmc", "categories", "modifier")
    assert [{k: r.get(k) for k in keep} for r in _named(stack, "Forest")] == [
        {k: r.get(k) for k in keep} for r in before
    ]
    assert not _named(stack, "Arcane Signet")


async def test_a_deleted_binder_tag_comes_back_on_its_entries(binder, stack: Stack) -> None:
    trade, plain = _tag(stack, 301, "trade"), _tag(stack, 302, "plain")
    both, one, none = _put(stack, tags=[trade, plain]), _put(stack, OTHER, tags=[trade]), _put(stack, 5007)
    rows = stack.ark.collections["alice"]
    r = await _post(binder, "btags", action="delete", was_name="trade", confirmed="1")
    assert rows[both]["tags"] == [plain] and not rows[one]["tags"], r.text
    token = re.search(r"[?&]undo=([A-Za-z0-9_-]+)", r.headers["location"]).group(1)
    r = await _post(binder, "btags", action="undo", token=token)
    page = (await binder.http.get(r.headers["location"])).text
    assert _notice(page) == "Undone. “trade” is back, on every entry of your binder that had it."
    back = next(t["id"] for t in stack.ark.collection_tag_lists["alice"].values() if t["name"] == "trade")
    assert sorted(rows[both]["tags"]) == sorted([plain, back]) and rows[one]["tags"] == [back]
    assert not rows[none]["tags"]


async def test_a_binder_tag_that_is_back_on_some_entries_only_says_so_and_goes_on(
    binder, stack: Stack
) -> None:
    trade = _tag(stack, 301, "trade")
    ids = [_put(stack, pid, tags=[trade]) for pid in (SOL, OTHER)]
    rows = stack.ark.collections["alice"]
    r = await _post(binder, "btags", action="delete", was_name="trade", confirmed="1")
    token = re.search(r"[?&]undo=([A-Za-z0-9_-]+)", r.headers["location"]).group(1)
    real, refuse = stack.ark.transport.handler, {"on": True}

    async def handler(req: httpx.Request) -> httpx.Response:
        if refuse["on"] and req.method != "GET" and re.search(r"/collection/(v2/)?\d+/", req.url.path):
            return httpx.Response(400, json={"detail": "no"})
        return real(req)

    stack.ark.transport.handler = handler
    r = await _post(binder, "btags", action="undo", token=token)
    page = (await binder.http.get(r.headers["location"])).text
    assert "not yet on every entry that had it. Undo puts it on the others." in _notice(page), page[:900]
    refuse["on"] = False
    token = re.search(r"[?&]undo=([A-Za-z0-9_-]+)", r.headers["location"]).group(1)
    r = await _post(binder, "btags", action="undo", token=token)
    assert "ok=btag_undone" in r.headers["location"], r.headers["location"]
    assert all(len(rows[rid]["tags"]) == 1 for rid in ids)


async def test_a_binder_tag_whose_making_was_not_answered_goes_back_on_its_entries(
    binder, stack: Stack
) -> None:
    ids = [_put(stack, pid, tags=[_tag(stack, 301, "trade")]) for pid in (SOL, OTHER)]
    rows = stack.ark.collections["alice"]
    r = await _post(binder, "btags", action="delete", was_name="trade", confirmed="1")
    token = re.search(r"[?&]undo=([A-Za-z0-9_-]+)", r.headers["location"]).group(1)
    real, lost = stack.ark.transport.handler, []

    async def handler(req: httpx.Request) -> httpx.Response:
        answer = real(req)
        answer = await answer if hasattr(answer, "__await__") else answer
        if req.method == "POST" and "tag" in req.url.path.lower() and not lost:
            lost.append(req.url.path)
            raise httpx.ReadTimeout("lost", request=req)
        return answer

    stack.ark.transport.handler = handler
    await _post(binder, "btags", action="undo", token=token)
    assert lost and any(t["name"] == "trade" for t in stack.ark.collection_tag_lists["alice"].values())
    if not all(rows[rid]["tags"] for rid in ids):
        r = await _post(binder, "btags", action="undo", token=token)
        assert "ok=btag_undone" in r.headers["location"], r.headers["location"]
    (back,) = (t["id"] for t in stack.ark.collection_tag_lists["alice"].values() if t["name"] == "trade")
    assert all(rows[rid]["tags"] == [back] for rid in ids)


async def test_a_removed_pin_comes_back_with_its_copies_and_note(binder, stack: Stack) -> None:
    _seed_lists(stack.ark)
    pin = stack.ark.account.pins[WHO][0]
    pin["quantity"], pin["notes"] = 3, "for the cube"
    r = await _post(binder, "pins", action="unpin", pin_id="31", confirmed="1")
    token = re.search(r"[?&]undo=([A-Za-z0-9_-]+)", r.headers["location"]).group(1)
    r = await _post(binder, "pins", action="undo", token=token)
    assert r.status_code == 303, r.text
    (back,) = stack.ark.account.pins[WHO]
    assert (back["quantity"], back["notes"]) == (3, "for the cube")


async def test_a_custom_card_made_again_says_that_decks_keep_the_blank(binder, stack: Stack) -> None:
    _seed_lists(stack.ark)
    r = await _post(
        binder, "custom", action="delete", was_name="Grizzled Mentor", confirmed="1", understood="1"
    )
    token = re.search(r"[?&]undo=([A-Za-z0-9_-]+)", r.headers["location"]).group(1)
    r = await _post(binder, "custom", action="undo", token=token)
    assert r.status_code == 303, re.findall("notice.{0,200}", r.text)
    page = (await binder.http.get(r.headers["location"])).text
    assert _notice(page) == (
        "“Grizzled Mentor” is in your custom cards again. Decks that had it keep the blank card."
    )


def _watched(stack: Stack) -> list[tuple[str, str]]:
    with stack.gw.decks.db.tx() as c:
        return [tuple(r) for r in c.execute("SELECT name, list_name FROM watch_cards ORDER BY name")]


def _printings(*names: str) -> list[dict]:
    return [
        {"scryfall_id": f"id-{n}", "name": n, "set": "cmr", "collector_number": str(i + 1)}
        for i, n in enumerate(names)
    ]


async def test_a_watch_limit_keeps_what_fits_and_two_lists_are_never_joined(binder, stack: Stack) -> None:
    sub, prices = stack.h.idp.user["sub"], stack.gw.prices
    stack.gw.live.set("watch_max_cards", 2, by="admin-1")
    with pytest.raises(DeckError, match="at most 2 cards; 2 were watched"):
        prices.watch_printings(sub, _printings("Forest", "Island", "Opt"))
    assert [n for n, _ in _watched(stack)] == ["Forest", "Island"]
    with stack.gw.decks.db.tx() as c:
        for name in ("Keep", "Trade"):
            prices._ensure_list(c, sub, name, int(time.time()))
        c.execute("UPDATE watch_cards SET list_name = 'Keep' WHERE name = 'Forest'")
        c.execute("UPDATE watch_cards SET list_name = 'Trade' WHERE name = 'Island'")
    with pytest.raises(DeckError, match="You already have a list called “Trade”"):
        prices.rename_list(sub, "Keep", "Trade")
    assert _watched(stack) == [("Forest", "Keep"), ("Island", "Trade")]
    assert prices.rename_list(sub, "Keep", "Kept") == "Kept"
    assert _watched(stack) == [("Forest", "Kept"), ("Island", "Trade")]


async def test_an_edited_custom_card_goes_back_and_a_lost_picture_is_named(binder, stack: Stack) -> None:
    _seed_lists(stack.ark)
    card = stack.ark.account.customs[WHO][0]
    before = dict(card)
    r = await _post(
        binder, "custom", action="edit", was_name="Grizzled Mentor", f_n="Old Mentor", f_t="Creature"
    )
    token = re.search(r"[?&]undo=([A-Za-z0-9_-]+)", r.headers["location"]).group(1)
    r = await _post(binder, "custom", action="undo", token=token)
    assert r.status_code == 303, r.text
    assert {k: card[k] for k in before if before[k]} == {k: v for k, v in before.items() if v}
    card["frontImageUrl"] = "https://img.test/mentor.png"
    r = await _post(
        binder, "custom", action="delete", was_name="Grizzled Mentor", confirmed="1", understood="1"
    )
    token = re.search(r"[?&]undo=([A-Za-z0-9_-]+)", r.headers["location"]).group(1)
    r = await _post(binder, "custom", action="undo", token=token)
    page = (await binder.http.get(r.headers["location"])).text
    assert "is in your custom cards again" in _notice(page) and "picture" not in _notice(page)
    (back,) = [c for c in stack.ark.account.customs[WHO] if c["frontName"] == "Grizzled Mentor"]
    assert back["frontImageUrl"] == "https://img.test/mentor.png"
    r = await _post(
        binder, "custom", action="delete", was_name="Grizzled Mentor", confirmed="1", understood="1"
    )
    token = re.search(r"[?&]undo=([A-Za-z0-9_-]+)", r.headers["location"]).group(1)
    _refuse(stack, lambda req: b"mentor.png" in req.content)
    r = await _post(binder, "custom", action="undo", token=token)
    page = (await binder.http.get(r.headers["location"])).text
    assert "without its picture: upload that again" in _notice(page)


async def test_a_finish_the_printing_is_not_made_in_is_told(binder, stack: Stack) -> None:
    r = await _send(
        binder,
        "POST",
        "/collection/api/add",
        {"items": [{"name": "Cultivate", "quantity": 2, "finish": "foil"}]},
    )
    (row,) = stack.ark.collections["alice"].values()
    assert (row["quantity"], row["modifier"]) == (2, "Normal")
    said = r.json()["message"]
    assert "Not saved as Foil" in said and "Cultivate (CMR 424)" in said, said
    assert r.json()["finish_note"] in said
    r = await _send(binder, "POST", "/collection/api/add", {"items": [{"name": "Cultivate", "quantity": 1}]})
    assert "Not saved as" not in r.json()["message"] and "finish_note" not in r.json()


async def test_details_from_a_page_that_is_out_of_date_change_only_what_was_pressed(
    binder, stack: Stack
) -> None:
    trade, plain, late = _tag(stack, 301, "trade"), _tag(stack, 302, "plain"), _tag(stack, 303, "late")
    rid = _put(stack, tags=[trade], purchasePrice=3.5)
    page = (await binder.http.get(f"/collection?details={rid}", headers=NAV)).text
    was = html.unescape(re.search(r"name='was' value='([^']*)'", page).group(1))
    row = stack.ark.collections["alice"][rid]
    row.update(modifier="Foil", tags=[trade, late], purchasePrice=9.0)
    name = row["card"]["oracleCard"]["name"]
    form = {
        "csrf": await binder.csrf("/collection"),
        "action": "details",
        "id": str(rid),
        "name": name,
        "finish": "nonfoil",
        "condition": "LP",
        "language": "EN",
        "purchase_price": "3.50",
        "tags_shown": "1",
        "tag:plain": "1",
        "was": was,
    }
    r = await binder.http.post("/collection", data=form)
    assert "ok=updated" in r.headers["location"], r.headers["location"]
    assert (row["modifier"], row["purchasePrice"], sorted(row["tags"])) == ("Foil", 9.0, [plain, late])
    assert row["condition"] == 2
    shown = {**json.loads(was), "condition": "LP", "tags": ["plain", "late"]}
    body = {k: shown[k] for k in ("finish", "condition", "language", "purchase_price", "tags")}
    r = await _send(
        binder, "POST", f"/collection/api/rows/{rid}", {**body, "purchase_price": "4", "was": shown}
    )
    assert r.status_code == 200 and r.json()["row"]["finish"] == "foil", r.text
    assert (row["modifier"], row["purchasePrice"]) == ("Foil", 4.0)
    r = await _send(binder, "POST", f"/collection/api/rows/{rid}", {**body, "was": shown})
    assert r.status_code == 200 and float(r.json()["row"]["purchase_price"]) == 4.0, r.text


def _refuse(stack: Stack, when) -> dict[str, bool]:
    real, state = stack.ark.transport.handler, {"on": True}

    async def handler(req: httpx.Request) -> httpx.Response:
        if state["on"] and when(req):
            return httpx.Response(500, json={"detail": "down"})
        resp = real(req)
        return await resp if inspect.isawaitable(resp) else resp

    stack.ark.transport.handler = handler
    return state


async def _import(binder, text: str) -> str:
    r = await binder.http.post(
        "/collection", data={"csrf": await binder.csrf("/collection"), "action": "import", "text": text}
    )
    return r.headers["location"].split("=", 1)[1]


async def test_an_import_stops_when_a_lookup_fails_and_goes_on_later(binder, stack: Stack) -> None:
    looked = []

    def second_lookup(req: httpx.Request) -> bool:
        if req.method != "GET" or not req.url.path.endswith("/cards/v2/"):
            return False
        looked.append(req.url)
        return len(looked) > 1

    down = _refuse(stack, second_lookup)
    jid = await _import(binder, "1 Sol Ring\n1 Forest\n1 Cultivate")
    stopped = await _poll(binder, f"/collection/api/import/{jid}", ("failed", "stopped", "done"))
    assert stopped["state"] != "done", stopped
    page = (await binder.http.get("/collection", headers=NAV)).text
    assert "value='import_resume'" in page and "Not found" not in page
    down["on"] = False
    csrf = await binder.csrf("/collection")
    await binder.http.post("/collection", data={"csrf": csrf, "action": "import_resume", "job": jid})
    await _poll(binder, f"/collection/api/import/{jid}", ("done",))
    assert sorted(r["quantity"] for r in stack.ark.collections["alice"].values()) == [1, 1, 1]


async def test_a_card_that_could_not_be_looked_up_is_not_called_unknown(binder, stack: Stack) -> None:
    _refuse(stack, lambda req: req.url.path.endswith("/cards/v2/"))
    r = await _send(binder, "POST", "/collection/api/add", {"items": [{"name": "Sol Ring", "quantity": 1}]})
    assert r.status_code == 503 and "find" not in r.json()["message"].lower(), r.text


async def test_an_import_ended_early_names_the_card_that_may_be_in(binder, stack: Stack) -> None:
    down = {"on": False}
    real = stack.ark.transport.handler

    async def handler(req: httpx.Request) -> httpx.Response:
        if down["on"]:
            raise httpx.ReadTimeout("no answer", request=req)
        resp = real(req)
        resp = await resp if inspect.isawaitable(resp) else resp
        if req.method != "GET" and "/collection/" in req.url.path:
            down["on"] = len(stack.ark.collections["alice"]) > 1
            if down["on"]:
                raise httpx.ReadTimeout("no answer", request=req)
        return resp

    stack.ark.transport.handler = handler
    jid = await _import(binder, "1 Sol Ring\n1 Forest\n1 Cultivate")
    await _poll(binder, f"/collection/api/import/{jid}", ("failed", "stopped"))
    csrf = await binder.csrf("/collection")
    r = await binder.http.post("/collection", data={"csrf": csrf, "action": "import_done", "job": jid})
    down["on"] = False
    page = html.unescape((await binder.http.get(r.headers["location"], headers=NAV)).text)
    assert "“Forest” of that line was being sent when it stopped, so it may be in your binder already" in page


async def test_an_export_has_every_entry_or_says_so(binder, stack: Stack, monkeypatch) -> None:
    for _ in range(5_050):
        _put(stack, quantity=1)
    r = await binder.http.get("/collection/export.csv")
    assert r.status_code == 200 and len(r.text.strip().splitlines()) == 5_051
    monkeypatch.setattr(collection.CollectionService.all_rows, "__kwdefaults__", {"max_pages": 2})
    r = await binder.http.get("/collection/export.csv")
    assert r.status_code == 303
    page = (await binder.http.get(r.headers["location"], headers=NAV)).text
    assert "more than 1,000 entries, too many for one file, so no file was made" in page


async def test_remove_with_an_old_count_takes_nothing_out(binder, stack: Stack) -> None:
    rid = _put(stack, quantity=5)
    rows = stack.ark.collections["alice"]
    r = await _send(binder, "DELETE", f"/collection/api/rows/{rid}?name=Sol%20Ring&seen=1")
    assert r.status_code == 409 and r.json()["quantity"] == 5 and rows[rid]["quantity"] == 5, r.text
    assert "Your binder holds 5 copies of Sol Ring now, not 1" in r.json()["message"]
    form = {"csrf": await binder.csrf("/collection"), "id": str(rid), "name": "Sol Ring", "action": "remove"}
    r = await binder.http.post("/collection", data={**form, "seen": "1"})
    assert rows[rid]["quantity"] == 5
    assert "nothing was removed" in (await binder.http.get(r.headers["location"], headers=NAV)).text
    r = await _send(binder, "DELETE", f"/collection/api/rows/{rid}?name=Sol%20Ring&seen=5")
    assert r.status_code == 200 and rid not in rows


async def test_the_kept_binder_follows_a_renamed_and_a_deleted_tag(binder, stack: Stack) -> None:
    rid = _put(stack, tags=[_tag(stack, 301, "trade"), _tag(stack, 302, "plain")])
    sub = stack.h.idp.user["sub"]
    r = await binder.http.post(
        "/collection", data={"csrf": await binder.csrf("/collection"), "action": "value"}
    )

    def kept() -> list[str]:
        with stack.gw.decks.db.tx() as c:
            got = c.execute(
                "SELECT row_json FROM binder_records WHERE sub = ? AND rid = ?", (sub, rid)
            ).fetchone()
        return json.loads(got[0])["tags"] if got else []

    for _ in range(200):
        if kept():
            break
        await asyncio.sleep(0.02)
    assert sorted(kept()) == ["plain", "trade"], r.text
    r = await _post(binder, "btags", action="edit", was_name="trade", name="swap", color="#336699")
    assert r.status_code == 303 and sorted(kept()) == ["plain", "swap"], r.text
    await _post(binder, "btags", action="delete", was_name="swap", confirmed="1")
    assert kept() == ["plain"]


async def test_undo_of_a_new_custom_card_takes_it_away(binder, stack: Stack) -> None:
    _seed_lists(stack.ark)
    r = await _post(binder, "custom", action="create", f_n="My Token", f_t="Creature")

    def names() -> list[str]:
        return [c["frontName"] for c in stack.ark.account.customs[WHO]]

    assert "My Token" in names()
    token = re.search(r"[?&]undo=([A-Za-z0-9_-]+)", r.headers["location"]).group(1)
    down = _refuse(stack, lambda req: req.method != "GET" and "customCards" in req.url.path)
    r = await _post(binder, "custom", action="undo", token=token)
    assert "My Token" in names()
    down["on"] = False
    r = await _post(binder, "custom", action="undo", token=token)
    assert r.status_code == 303 and "My Token" not in names(), r.text


async def test_package_settings_from_an_old_page_keep_the_newer_parts(stack: Stack) -> None:
    b, token = await _member(stack)
    try:
        made = await _browser_apply(stack.h, (await _new_package(stack, token))["proposal_id"])
        pid = int(made["result"]["deck_id"])
        page = (await b.http.get(f"/decks/{pid}/settings")).text
        old = {
            k: html.unescape(v)
            for k, v in re.findall(r"type='hidden' name='(was_\w+)' value='([^']*)'", page)
        }
        block = stack.ark.decks[pid]["cardPackage"]
        block.update({"keywords": "from tab A", "intendedFormats": [3]})
        r = await b.http.post(
            f"/decks/{pid}/package-settings",
            data={
                "csrf": await b.csrf("/decks"),
                **old,
                "keywords": "fetchlands",
                "budget": "4",
                "format": [f for f in old.get("was_format_list", "").split("\n") if f],
            },
        )
        assert r.status_code == 303, r.text
        block = stack.ark.decks[pid]["cardPackage"]
        assert (block["keywords"], block["budget"], block["intendedFormats"]) == ("from tab A", 4, [3])
    finally:
        await b.aclose()


async def test_a_name_with_the_pages_own_hyphen_is_read_as_the_card(binder, stack: Stack) -> None:
    rid = _put(stack)
    row = stack.ark.collections["alice"][rid]
    row["card"]["oracleCard"]["name"] = "Fire-Lit Thicket"
    r = await _send(
        binder, "POST", f"/collection/api/rows/{rid}", {"delta": 1, "name": "Fire\u2011Lit\u00a0Thicket"}
    )
    assert r.status_code == 200 and row["quantity"] == 3, r.text
    assert [c.name for c in parse_decklist("1 Fire\u2011Lit\u00a0Thicket")] == ["Fire-Lit Thicket"]
    assert cardquery.parse({"q": "Fire\u2011Lit Thicket"}).name == "Fire-Lit Thicket"


def _hidden(page: str, form_id: str) -> dict[str, str]:
    form = page.split(f"id='{form_id}'", 1)[1].split("</form>", 1)[0]
    return dict(re.findall(r"type='hidden' name='([^']+)' value='([^']*)'", form))


async def test_a_form_sent_twice_adds_its_cards_once(binder, stack: Stack, monkeypatch) -> None:
    def copies() -> list[int]:
        return sorted(r["quantity"] for r in stack.ark.collections.get("alice", {}).values())

    async def send(form: dict[str, str]) -> str:
        r = await binder.http.post("/collection", data=form)
        assert r.status_code == 303
        if m := re.search(r"/collection\?import=([\w-]+)", r.headers["location"]):
            await _poll(binder, f"/collection/api/import/{m[1]}", ("done",))
        return html.unescape((await binder.http.get(r.headers["location"], headers=NAV)).text)

    page = (await binder.http.get("/collection?add=1", headers=NAV)).text
    add = {**_hidden(page, "col-addform"), "name": "Sol Ring", "quantity": "2"}
    await send(add)
    assert "“Sol Ring” was already added from this page, so nothing was added twice." in await send(add)
    assert copies() == [2]
    await send({**add, "name": "Forest"})
    assert copies() == [2, 2]
    listed = {**_hidden(page, "col-importform"), "text": "3 Cultivate"}
    await send(listed)
    assert "This list was already added from this page" in await send(listed)
    assert copies() == [2, 2, 3]
    down = _refuse(stack, lambda req: req.url.path.endswith("/cards/v2/"))
    fresh = {**_hidden(page, "col-addform"), "name": "Island", "quantity": "1"}
    await send(fresh)
    down["on"] = False
    await send(fresh)
    assert copies() == [1, 2, 2, 3]
    monkeypatch.setattr(saves, "BOOT", "00000000")
    lines = "4 Swamp\n1 Nope <b>"
    for sent, said, more in (
        (add, "“Sol Ring”", 2),
        ({**listed, "text": lines}, "this list", 4),
    ):
        had = copies()
        r = await binder.http.post("/collection", data=sent)
        assert r.status_code == 409 and copies() == had
        assert f"it is not known whether {said} was added already" in html.unescape(r.text)
        form = r.text.split("sendagain'>", 1)[1].split("</form>", 1)[0]
        again = dict(re.findall(r"name='([^']+)' value='([^']*)'", form))
        if "text" in sent:
            again["text"] = html.unescape(form.split("rows='12'>\n", 1)[1].split("</textarea>")[0])
            assert again["text"] == lines
        assert (
            again["save_id"] != sent["save_id"]
            and {**again, "save_id": ""}.items()
            >= {
                **{k: v for k, v in sent.items() if k != "csrf"},
                "save_id": "",
            }.items()
        )
        await send(again)
        assert sum(copies()) == sum(had) + more


async def test_an_undo_on_lists_that_was_refused_can_be_pressed_again(binder, stack: Stack) -> None:
    trade = _tag(stack, 301, "trade")
    r = await _post(binder, "btags", action="edit", was_name="trade", name="swap", color="#336699")
    token = re.search(r"[?&]undo=([A-Za-z0-9_-]+)", r.headers["location"]).group(1)
    down = _refuse(stack, lambda req: req.method != "GET" and "tag" in req.url.path.lower())
    await _post(binder, "btags", action="undo", token=token)
    tags = stack.ark.collection_tag_lists["alice"]
    assert tags[trade]["name"] == "swap"
    down["on"] = False
    await _post(binder, "btags", action="undo", token=token)
    assert tags[trade]["name"] == "trade"


AESI, MAGE = "Aesi, Tyrant of Gyre Strait", "Fathom Mage"
TO_THE_OLD_ONE = {
    "removed": {"action": "remove"},
    "one more copy": {"action": "add", "quantity": 1},
    "color tag": {"action": "set_label", "label": "Lend", "color": "#112233"},
    "finish": {"action": "set_finish", "finish": "nonfoil"},
    "mana value": {"action": "set_mana_value", "mana_value": 3},
    "companion": {"action": "set_companion", "companion": True},
}


@pytest.mark.parametrize("case", TO_THE_OLD_ONE)
async def test_a_new_commander_and_a_change_to_the_old_one_are_both_made(stack: Stack, case: str) -> None:
    ark = stack.ark
    token = await linked_user(stack)
    real, sent = ark.transport.handler, []

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/modifyCards/v2/"):
            body = json.loads(req.content)["cards"]
            sent.extend(e["deckRelationId"] for e in body if e["action"] != "add")
        return real(req)

    ark.transport.handler = handler
    old = next(c for c in ark.decks[42]["cards"] if c["card"]["oracleCard"]["name"] == AESI)

    def said(r: dict) -> dict:
        own = {k: r.get(k) or None for k in ("quantity", "modifier", "label", "customCmc", "companion")}
        return {**own, "label": None if own["label"] == ",#656565" else own["label"]}

    before = said(old)
    asked = {"name": AESI, **TO_THE_OLD_ONE[case]}
    done = await _change(stack.h, token, asked, action="set_commander", name=MAGE)
    assert done["state"] == "applied", done
    assert len(sent) == len(set(sent)), sent
    named = {n: _named(stack, n) for n in (AESI, MAGE)}
    assert [("Commander" in r["categories"]) for r in named[MAGE]] == [True]
    if case == "removed":
        assert named[AESI] == []
        return
    (row,) = named[AESI]
    assert "Commander" not in (row["categories"] or [])
    want = {
        "one more copy": {"quantity": 2},
        "color tag": {"label": "Lend,#112233"},
        "finish": {"modifier": "Normal"},
        "mana value": {"customCmc": 3},
        "companion": {"companion": True},
    }[case]
    assert said(row) == {**before, **want}


async def test_a_package_of_more_than_forty_cards_goes_in_whole(stack: Stack) -> None:
    ark, token = stack.ark, await linked_user(stack)
    made = await _browser_apply(stack.h, (await _new_package(stack, token))["proposal_id"])
    pid = int(made["result"]["deck_id"])
    names = [f"Kept Card {i:02d}" for i in range(55)]
    plain = ark.printing(SOL)
    rows = []
    for i, name in enumerate(names):
        printing = copy.deepcopy(plain)
        printing.update({"id": 88_000 + i, "collectorNumber": f"{900 + i}"})
        printing["oracleCard"]["name"] = name
        rows.append(
            {
                "id": 990_000 + i,
                "quantity": 1,
                "modifier": "Normal",
                "categories": ["Ramp"],
                "card": printing,
            }
        )
    ark.decks[pid]["cards"] = rows
    p = structured(
        await call(stack.h, token, "propose_add_package", {"deck_id": "42", "package_id": str(pid)})
    )
    assert p["ok"], p
    done = await apply_any(stack.h, token, p["proposal_id"])
    assert done["state"] == "applied", done
    have = {c["card"]["oracleCard"]["name"] for c in ark.decks[42]["cards"]}
    assert set(names) <= have


async def test_a_new_printing_names_the_note_it_loses_and_waits(stack: Stack) -> None:
    token = await linked_user(stack)
    _named(stack, "Sol Ring")[0]["notes"] = "signed by the artist"
    ring = {"action": "set_printing", "name": "Sol Ring", "set_code": "sld", "collector_number": "1075"}
    p = structured(await call(stack.h, token, "propose_deck_changes", {"deck_id": "42", "changes": [ring]}))
    assert "Sol Ring: its card note on Archidekt is lost" in p["diff"], p["diff"]
    assert (
        modes.risk_of("edit", stack.gw.decks.db.get_proposal(p["proposal_id"], "user-1")["rows"])[0] == "high"
    )


@pytest.mark.parametrize("finishes", [("nonfoil", "foil"), (None, None), ("foil", "foil")])
@pytest.mark.parametrize("zone", ["main", "side"])
async def test_one_new_card_added_in_two_places_goes_to_both(stack: Stack, finishes, zone: str) -> None:
    token = await linked_user(stack)
    names = ("Land", "Wish") if zone == "main" else ("Maybeboard", "Sideboard")
    adds = [
        {"action": "add", "name": "Swamp", "quantity": n, "category": cat, "zone": zone}
        | ({"finish": finish} if finish else {})
        for n, cat, finish in zip((1, 2), names, finishes, strict=True)
    ]
    p = structured(await call(stack.h, token, "propose_deck_changes", {"deck_id": "42", "changes": adds}))
    assert f", in {names[0]}" in p["diff"] and f", in {names[1]}" in p["diff"], p["diff"]
    done = await stack.gw.decks.apply(stack.h.idp.user["sub"], p["proposal_id"], via="browser")
    assert done["state"] == "applied" and done["result"]["verified"], done
    rows = {(c["categories"][0], c["quantity"], c["modifier"]) for c in _named(stack, "Swamp")}
    made = ["Foil" if f == "foil" else "Normal" for f in finishes]
    assert rows == {(names[0], 1, made[0]), (names[1], 2, made[1])}


@pytest.mark.parametrize(("action", "name"), [("remove", "Forest"), ("add", "Swamp")])
async def test_zero_copies_are_refused_and_nothing_is_planned(stack: Stack, action: str, name: str) -> None:
    token = await linked_user(stack)
    out = await call(
        stack.h,
        token,
        "propose_deck_changes",
        {"deck_id": "42", "changes": [{"action": action, "name": name, "quantity": 0}]},
    )
    assert f"quantity must be 1 or more for {action}" in str(out), out
    assert not stack.gw.decks.db.list_proposals(stack.h.idp.user["sub"], 10)


async def test_a_removal_names_the_card_note_it_loses(stack: Stack) -> None:
    token = await linked_user(stack)
    _named(stack, "Harmonize")[0]["notes"] = "signed by the artist"
    p = structured(
        await call(
            stack.h,
            token,
            "propose_deck_changes",
            {"deck_id": "42", "changes": [{"action": "remove", "name": "Harmonize"}]},
        )
    )
    assert "Harmonize: its card note on Archidekt is lost" in p["diff"], p["diff"]


def _marked_deck(stack: Stack) -> None:
    deck = stack.ark.decks[42]
    rows = [c for c in deck["cards"] if c["quantity"] == 1]
    rows[3]["companion"], rows[4]["flippedDefault"], rows[5]["customCmc"] = True, True, 2
    rows[6].update(customCmc=0, label="Buy,#ff0000")
    rows[7]["label"] = ",#00ff00"
    deck.update(description='{"ops":[{"insert":"Win with lands\\n"}]}', edhBracket=3, unlisted=True)


def _kept_marks(stack: Stack, deck_id: int | str) -> list[tuple]:
    return sorted(
        (
            c["card"]["oracleCard"]["name"],
            c["quantity"],
            bool(c.get("companion")),
            bool(c.get("flippedDefault")),
            -1.0 if c.get("customCmc") is None else float(c["customCmc"]),
            (c.get("label") or "").replace(",#656565", ""),
            tuple(c.get("categories") or ()),
        )
        for c in stack.ark.decks[int(deck_id)]["cards"]
    )


async def test_a_new_deck_from_a_snapshot_has_all_that_the_snapshot_holds(stack: Stack) -> None:
    token = await linked_user(stack)
    _marked_deck(stack)
    _named(stack, "Harmonize")[0]["notes"] = "signed by the artist"
    want, sub, decks = _kept_marks(stack, 42), stack.h.idp.user["sub"], stack.gw.decks
    done = await _change(stack.h, token, action="add", card_name="Arcane Signet", quantity=1)
    p = await decks.propose_deck_from_snapshot(sub, done["snapshot_id"])
    for said in ("mana value 2", "companion", "back face shown", "Harmonize: comes back without"):
        assert said in p["diff"], (said, p["diff"])
    out = await decks.apply(sub, p["proposal_id"], via="browser")
    assert out["state"] == "applied" and out["result"]["verified"], out
    assert _kept_marks(stack, out["result"]["deck_id"]) == want
    made = stack.ark.decks[int(out["result"]["deck_id"])]
    assert "Win with lands" in made["description"] and made["edhBracket"] == 3 and made["unlisted"] is True
    assert [n.split(":")[0] for n in out["result"]["not_back"]] == ["Harmonize"]


@pytest.mark.parametrize("ending", ["json", "csv"])
async def test_an_exported_deck_comes_back_with_its_marks(stack: Stack, ending: str) -> None:
    await linked_user(stack)
    _marked_deck(stack)
    b = Browser(stack.h)
    await b.login()
    text = (await b.http.get(f"/decks/42/export.{ending}")).text
    sub, decks = stack.h.idp.user["sub"], stack.gw.decks
    p = await decks.propose_new_deck(sub, name="Again", deck_format="commander", **{f"{ending}_text": text})
    out = await decks.apply(sub, p["proposal_id"], via="browser")
    assert out["state"] == "applied" and out["result"]["verified"], out
    assert _kept_marks(stack, out["result"]["deck_id"]) == _kept_marks(stack, 42)


TAGGED = {"action": "add", "name": "Forest", "quantity": 2, "label": "Buy", "color": "#ff0000"}


@pytest.mark.parametrize(
    "changes",
    [
        [{"action": "remove", "name": "Forest", "quantity": 3}, TAGGED],
        [{"action": "set_quantity", "name": "Forest", "quantity": 4}, TAGGED],
        [
            {**TAGGED, "name": "Opt", "quantity": 1},
            {"action": "add", "name": "Opt"},
            {"action": "set_quantity", "name": "Opt", "quantity": 3},
        ],
    ],
)
async def test_a_mix_that_can_not_be_carried_out_is_refused_at_the_plan(stack: Stack, changes) -> None:
    token = await linked_user(stack)
    out = await call(stack.h, token, "propose_deck_changes", {"deck_id": "42", "changes": changes})
    assert "Make the two changes one after the other." in str(out), out


async def test_a_count_for_a_card_that_is_not_in_the_maybeboard_yet_puts_it_there(stack: Stack) -> None:
    token = await linked_user(stack)
    await _change(stack.h, token, action="set_quantity", name="Forest", quantity=3, zone="side")
    assert [(c["quantity"], c["categories"]) for c in _named(stack, "Forest")][1:] == [(3, ["Maybeboard"])]


async def test_a_two_faced_card_named_by_its_front_keeps_its_marks_and_is_right(stack: Stack) -> None:
    await linked_user(stack)
    cards = [{"name": "Delver of Secrets", "quantity": 1, "back_face": True, "custom_mana_value": 3}]
    sub, decks = stack.h.idp.user["sub"], stack.gw.decks
    p = await decks.propose_new_deck(
        sub, name="Again", deck_format="modern", json_text=json.dumps({"cards": cards})
    )
    out = await decks.apply(sub, p["proposal_id"], via="browser")
    assert out["state"] == "applied" and out["result"]["verified"], out


async def test_a_restore_brings_back_a_color_tag_without_a_name(stack: Stack) -> None:
    token = await linked_user(stack)
    _named(stack, "Harmonize")[0]["label"] = ",#ff0000"
    done = await _change(stack.h, token, action="add", card_name="Arcane Signet", quantity=1)
    _named(stack, "Harmonize")[0]["label"] = ",#656565"
    decks, sub = stack.gw.decks, stack.h.idp.user["sub"]
    p = await decks.propose_restore(sub, done["snapshot_id"])
    assert "without a name (#ff0000)" in p["diff"], p["diff"]
    out = await decks.apply(sub, p["proposal_id"], via="browser")
    assert out["result"]["verified"] and _named(stack, "Harmonize")[0]["label"] == ",#ff0000"


@pytest.mark.parametrize("how", ["snapshot", "json", "csv", "text"])
async def test_a_deck_made_anew_keeps_the_settings_of_its_categories(stack: Stack, how: str) -> None:
    token = await linked_user(stack)
    ark = stack.ark.decks[42]
    rows = [c for c in ark["cards"] if c["quantity"] == 1]
    keys = ("isPremier", "includedInDeck", "includedInPrice")
    settings = {"Boss": (True, True, True), "Later": (False, False, True), "Proxies": (False, True, False)}
    if how != "text":
        settings["Ramp, cheap"] = (False, False, False)
    for n, (name, flags) in enumerate(settings.items()):
        rows[n]["categories"] = ["Ramp", name] if name in ("Proxies", "Ramp, cheap") else [name]
        ark["categories"].append({"id": 900 + n, "name": name, **dict(zip(keys, flags, strict=True))})
    rows[6].update(quantity=120, label="x" * 50 + ",#ff0000")
    decks, sub = stack.gw.decks, stack.h.idp.user["sub"]
    deck = await decks.get_deck(sub, "42")
    if how == "snapshot":
        done = await _change(stack.h, token, action="add", card_name="Arcane Signet", quantity=1)
        p = await decks.propose_deck_from_snapshot(sub, done["snapshot_id"])
    else:
        b = Browser(stack.h)
        await b.login()
        kinds = {
            "json": {"json_text": (await b.http.get("/decks/42/export.json")).text},
            "csv": {"csv_text": (await b.http.get("/decks/42/export.csv")).text},
            "text": {"decklist_text": deck_to_archidekt_text(deck)},
        }
        p = await decks.propose_new_deck(sub, name="Again", deck_format="commander", **kinds[how])
    out = await decks.apply(sub, p["proposal_id"], via="browser")
    assert out["result"]["verified"], out
    new = await decks.get_deck(sub, str(out["result"]["deck_id"]))
    want = {s["name"]: s for s in category_settings(deck)}
    assert {s["name"]: s for s in category_settings(new)} == want and set(want) >= set(settings)
    assert new.premier_keys() == deck.premier_keys()
    big = next(c for c in new.cards if c.quantity == 120)
    assert big.label == "x" * 50 + ",#ff0000"


async def test_a_maybeboard_that_counts_is_named_when_a_deck_is_made_anew(stack: Stack) -> None:
    token = await linked_user(stack)
    ark = stack.ark.decks[42]
    ark["categories"] = [c for c in ark["categories"] if c["name"] != "Maybeboard"]
    ark["categories"].append(
        {"id": 990, "name": "Maybeboard", "isPremier": False, "includedInDeck": True, "includedInPrice": True}
    )
    _named(stack, "Harmonize")[0]["categories"] = ["Maybeboard"]
    done = await _change(stack.h, token, action="add", card_name="Arcane Signet", quantity=1)
    decks, sub = stack.gw.decks, stack.h.idp.user["sub"]
    p = await decks.propose_deck_from_snapshot(sub, done["snapshot_id"])
    assert (
        "Category “Maybeboard”" in p["diff"]
        and "Categories page: Not in deck off, Not in price off." in p["diff"]
    ), p["diff"]
    out = await decks.apply(sub, p["proposal_id"], via="browser")
    assert out["result"]["verified"], out


async def test_every_changed_setting_of_a_side_category_is_named_when_a_deck_is_made_anew(
    stack: Stack,
) -> None:
    token = await linked_user(stack)
    ark = stack.ark.decks[42]
    ark["categories"] = [c for c in ark["categories"] if c["name"] not in ("Maybeboard", "Sideboard")]
    ark["categories"] += [
        {
            "id": 990,
            "name": "Maybeboard",
            "isPremier": False,
            "includedInDeck": False,
            "includedInPrice": True,
        },
        {
            "id": 991,
            "name": "Sideboard",
            "isPremier": True,
            "includedInDeck": False,
            "includedInPrice": False,
        },
    ]
    _named(stack, "Harmonize")[0]["categories"] = ["Maybeboard"]
    _named(stack, "Forest")[0]["categories"] = ["Sideboard"]
    done = await _change(stack.h, token, action="add", card_name="Arcane Signet", quantity=1)
    decks, sub = stack.gw.decks, stack.h.idp.user["sub"]
    p = await decks.propose_deck_from_snapshot(sub, done["snapshot_id"])
    said = p["diff"]
    assert "Not in price off" in said and "Premier on" in said, said
    assert "“Maybeboard”" in said and "“Sideboard”" in said, said


@pytest.mark.parametrize("how", ["named", "unused", "moved"])
async def test_a_category_with_a_custom_card_is_not_deleted_as_empty(stack: Stack, how: str) -> None:
    await linked_user(stack)
    ark = stack.ark.decks[42]
    ark["categories"].append(
        {"name": "Mentors", "isPremier": False, "includedInDeck": False, "includedInPrice": True}
    )
    custom = {"id": 41, "owner": 77, "frontName": "Grizzled Mentor", "frontTypes": "Creature"}
    ark["customCards"] = [{"id": 3100, "quantity": 1, "categories": ["Mentors"], "card": custom}]
    ark["categories"].append({"name": "Spare", "isPremier": False, "includedInDeck": True})
    decks, sub = stack.gw.decks, stack.h.idp.user["sub"]
    if how == "unused":
        p = await decks.propose_categories(sub, "42", [], delete_unused=True)
        assert "Mentors" not in [r["name"] for r in p["rows"]], p["rows"]
        await decks.apply(sub, p["proposal_id"], via="browser")
    else:
        to = {"move_cards_to": "Ramp"} if how == "moved" else {}
        with pytest.raises(DeckError, match="still has your custom card “Grizzled Mentor”"):
            await decks.propose_categories(sub, "42", [{"action": "delete", "category": "Mentors", **to}])
    kept = next(c for c in ark["categories"] if c["name"] == "Mentors")
    assert kept["includedInDeck"] is False


async def test_a_custom_card_filed_after_the_plan_keeps_its_category(stack: Stack) -> None:
    await linked_user(stack)
    ark = stack.ark.decks[42]
    ark["categories"].append({"name": "Mentors", "isPremier": False, "includedInDeck": True})
    decks, sub = stack.gw.decks, stack.h.idp.user["sub"]
    p = await decks.propose_categories(sub, "42", [{"action": "delete", "category": "Mentors"}])
    custom = {"id": 41, "owner": 77, "frontName": "Grizzled Mentor", "frontTypes": "Creature"}
    ark["customCards"] = [{"id": 3100, "quantity": 1, "categories": ["Mentors"], "card": custom}]
    with pytest.raises(DeckError):
        await decks.apply(sub, p["proposal_id"], via="browser")
    assert "Mentors" in [c["name"] for c in ark["categories"]]
