from __future__ import annotations

import copy
import html
import inspect
import json
import re
import time

import httpx
import pytest
from starlette.responses import JSONResponse, Response

from mtg_gateway import saves
from mtg_gateway.decks import DeckError

from .conftest import Stack, stack_with
from .test_browse_collection import NAV, linked
from .test_decks_and_proxy import call, linked_user, structured
from .test_lists_page import WHO, _notice, _post
from .test_lists_page import _seed as _seed_lists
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


async def _change(h, token: str, **change) -> dict:
    p = structured(await call(h, token, "propose_deck_changes", {"deck_id": "42", "changes": [change]}))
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
