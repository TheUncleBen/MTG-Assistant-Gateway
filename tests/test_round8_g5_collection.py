from __future__ import annotations

import asyncio
import html
import json
import re

import pytest

from mtg_gateway.collection import parse_collection_import
from mtg_gateway.collection_bulk import ImportStore

from .test_account_actions import _browser_apply
from .test_browse_collection import NAV, Stack, api, import_list, linked, stack_options  # noqa: F401

NORMAL_ONLY = 91043


def _held(stack: Stack) -> list[tuple[str, str, int]]:
    return sorted(
        (c["card"]["oracleCard"]["name"], c["modifier"], c["quantity"])
        for c in stack.ark.collections.get("alice", {}).values()
    )


def _number(page: str, form: str) -> str:
    found = re.search(rf"<form[^>]*{form}.*?name='save_id' value='([^']+)'", page, re.S)
    assert found, form
    return found.group(1)


def _said(page: str) -> str:
    notes = page.split("id='col-notes'", 1)[1].split("</div>", 1)[0]
    return html.unescape(re.sub(r"<[^>]+>", "", notes))


@pytest.mark.parametrize(
    ("given", "finish"),
    [
        ("Foil Etched", "etched"),
        ("etched foil", "etched"),
        ("foiled", "foil"),
        ("Surge Foil", "foil"),
        ("F", "foil"),
        ("Non-Foil", "nonfoil"),
        ("no", "nonfoil"),
        ("", "nonfoil"),
    ],
)
@pytest.mark.parametrize("column", ["Finish", "Printing"])
def test_k1_the_finish_words_other_programs_write_are_read(given: str, finish: str, column: str) -> None:
    (item,) = parse_collection_import(f"Quantity,Name,{column}\n2,Sol Ring,{given}\n")
    assert item["finish"] == finish and "finish_given" not in item


def test_k1_a_foil_named_in_the_condition_is_foil() -> None:
    items = parse_collection_import("Name,Condition\nOpt,Near Mint Foil\nOpt,Lightly Played\n")
    assert [(i["finish"], i["condition"]) for i in items] == [("foil", "NM"), ("nonfoil", "LP")]
    assert not any("condition_given" in i for i in items)


def test_k1_a_finish_written_behind_the_name_in_a_text_list_is_used() -> None:
    items = parse_collection_import("1 Sol Ring (CMR) 472 [Foil]\n1 Opt (foil)\n1 Island [Ramp]\n")
    assert [(i["name"], i["finish"]) for i in items] == [
        ("Sol Ring", "foil"),
        ("Opt", "foil"),
        ("Island", "nonfoil"),
    ]


async def test_k1_a_finish_that_cannot_be_read_is_named(stack: Stack) -> None:
    b = await linked(stack)
    try:
        text = "Quantity,Name,Finish\n2,Swamp,Shiny\n1,Opt,Foil Etched\n"
        r = await import_list(b, {"csrf": await b.csrf("/collection"), "action": "import", "text": text})
        said = _said((await b.http.get(r.headers["location"], headers=NAV)).text)
        assert "Kept as Normal, because “Shiny” is not a finish" in said and "line 2 (Swamp)" in said, said
        assert ("Swamp", "Normal", 2) in _held(stack)
    finally:
        await b.aclose()


@pytest.mark.parametrize(
    ("typed", "finish"),
    [
        ("Opt *F*", "Foil"),
        ("Opt [F]", "Foil"),
        ("Opt [FOIL]", "Foil"),
        ("Opt (foil)", "Foil"),
        ("Opt *E*", "Etched"),
        ("Opt [Foil Etched]", "Etched"),
        ("Opt", "Normal"),
    ],
)
async def test_k1_a_finish_typed_behind_the_name_is_used(stack: Stack, typed: str, finish: str) -> None:
    b = await linked(stack)
    try:
        form = {"csrf": await b.csrf("/collection"), "action": "add", "name": typed, "finish": "nonfoil"}
        r = await b.http.post("/collection", data=form)
        assert "ok=added" in r.headers["location"], r.headers
        assert _held(stack) == [("Opt", finish, 1)]
    finally:
        await b.aclose()


async def test_k1_a_word_in_brackets_that_is_no_finish_is_named(stack: Stack) -> None:
    b = await linked(stack)
    try:
        form = {"csrf": await b.csrf("/collection"), "action": "add", "name": "Opt [shiny]"}
        r = await b.http.post("/collection", data=form)
        said = _said((await b.http.get(r.headers["location"], headers=NAV)).text)
        assert "“[shiny]” is not a finish or a set code" in said, said
    finally:
        await b.aclose()


async def test_k2_restoring_a_cleared_binder_twice_from_one_page_adds_it_once(stack: Stack) -> None:
    b = await linked(stack)
    gateway = stack.h.app.state.gateway
    try:
        csrf = await b.csrf("/collection")
        for name, n in (("Opt", "2"), ("Island", "3")):
            form = {"csrf": csrf, "action": "add", "name": name, "quantity": n}
            await b.http.post("/collection", data=form)
        sub = "user-1"
        cleared = await b.http.post("/collection", data={"csrf": csrf, "action": "clear"})
        copy = (await _browser_apply(stack.h, cleared.headers["location"].rsplit("/", 1)[1]))["result"][
            "snapshot_id"
        ]
        assert _held(stack) == []
        await b.http.post("/collection", data={"csrf": csrf, "action": "add", "name": "Swamp"})
        page = (await b.http.get(f"/collection?restore={copy}", headers=NAV)).text
        form = {
            "csrf": csrf,
            "snapshot_id": copy,
            "confirm": "1",
            "save_id": _number(page, "id='col-restoref'"),
        }
        want = [("Island", "Normal", 3), ("Opt", "Normal", 2), ("Swamp", "Normal", 1)]
        for turn in range(3):
            r = await b.http.post("/collection/restore", data=form)
            assert r.status_code == 303, r.text
            for _ in range(200):
                done = await b.http.get(r.headers["location"], headers=NAV)
                if _held(stack) == want and turn == 0:
                    break
                await asyncio.sleep(0.01)
                if turn:
                    break
            if turn:
                assert "already put back" in done.text
            assert _held(stack) == want
            while (gateway_job := ImportStore(gateway.db).get(sub)) and gateway_job["state"] == "running":
                await asyncio.sleep(0.01)
    finally:
        await b.aclose()


async def test_k2_a_restore_sent_after_a_gateway_restart_adds_nothing(stack: Stack) -> None:
    b = await linked(stack)
    try:
        form = {"csrf": await b.csrf("/collection"), "snapshot_id": "x", "confirm": "1", "save_id": "0" * 24}
        r = await b.http.post("/collection/restore", data=form)
        assert r.status_code == 409 and "Nothing was added now" in r.text
    finally:
        await b.aclose()


async def test_k23_one_press_on_plus_counts_once_when_the_form_is_sent_again(stack: Stack) -> None:
    b = await linked(stack)
    try:
        csrf = await b.csrf("/collection")
        await b.http.post("/collection", data={"csrf": csrf, "action": "add", "name": "Opt", "quantity": "2"})
        page = (await b.http.get("/collection", headers=NAV)).text
        rid = re.search(r"data-id='([0-9]+)'", page).group(1)
        form = {"csrf": csrf, "id": rid, "save_id": _number(page, "class='qty ui-step'")}
        for action, held in (("inc", 3), ("inc", 3), ("dec", 2), ("dec", 2)):
            r = await b.http.post("/collection", data={**form, "action": action})
            assert r.status_code == 303 and "err=" not in r.headers["location"]
            assert _held(stack) == [("Opt", "Normal", held)]
        again = (await b.http.get("/collection", headers=NAV)).text
        r = await b.http.post(
            "/collection", data={**form, "action": "inc", "save_id": _number(again, "class='qty ui-step'")}
        )
        assert _held(stack) == [("Opt", "Normal", 3)]
        r = await b.http.post("/collection", data={**form, "action": "inc", "save_id": "0" * 24})
        assert _held(stack) == [("Opt", "Normal", 3)]
        assert "Nothing was changed now" in (await b.http.get(r.headers["location"], headers=NAV)).text
    finally:
        await b.aclose()


async def test_k29_an_import_of_a_member_who_is_gone_is_not_stored(stack: Stack) -> None:
    db = stack.h.app.state.gateway.db
    store = ImportStore(db)
    store.start("gone", "job", "import", [{"name": "Opt"}], None)
    assert store.get("gone") is None


async def _sol_ring(stack: Stack, b) -> int:
    csrf = await b.csrf("/collection")
    form = {"csrf": csrf, "action": "add", "name": "Sol Ring (CMR) 472", "quantity": "1"}
    await b.http.post("/collection", data=form)
    ((rid, row),) = stack.ark.collections["alice"].items()
    assert row["card"]["id"] == NORMAL_ONLY
    return rid


@pytest.mark.parametrize("told", [True, False])
async def test_r41_a_finish_the_printing_lacks_is_refused(stack: Stack, told: bool) -> None:
    b = await linked(stack)
    try:
        rid = await _sol_ring(stack, b)
        if not told:
            row = stack.ark.collections["alice"][rid]
            row["card"] = {k: v for k, v in row["card"].items() if k != "options"}
        csrf = await b.csrf("/collection")
        form = {"csrf": csrf, "action": "bulk", "do": "finish", "finish": "foil", "sel": f"{rid} Sol Ring"}
        r = await b.http.post("/collection", data=form)
        said = _said((await b.http.get(r.headers["location"], headers=NAV)).text)
        assert "does not list this printing of “Sol Ring” in Foil, only in Normal" in said, said
        r = await api(b, "POST", f"/collection/api/rows/{rid}", {"finish": "etched", "name": "Sol Ring"})
        assert r.status_code == 400 and "in Etched, only in Normal" in json.dumps(
            r.json(), ensure_ascii=False
        )
        form = {"csrf": csrf, "action": "details", "id": str(rid), "finish": "etched", "condition": "LP"}
        r = await b.http.post("/collection", data={**form, "name": "Sol Ring"})
        said = _said((await b.http.get(r.headers["location"], headers=NAV)).text)
        assert "in Etched, only in Normal. Nothing was changed." in said
        assert _held(stack) == [("Sol Ring", "Normal", 1)]
    finally:
        await b.aclose()


@pytest.mark.parametrize("copies", ["", "0", "-3", "2.5", "x", "20000"])
async def test_r252_copies_that_are_no_whole_number_are_refused(stack: Stack, copies: str) -> None:
    b = await linked(stack)
    try:
        form = {"csrf": await b.csrf("/collection"), "action": "add", "name": "Opt", "quantity": copies}
        r = await b.http.post("/collection", data=form)
        assert _held(stack) == []
        said = (await b.http.get(r.headers["location"], headers=NAV)).text
        assert "Copies must be a whole number from 1 to 9,999." in said
    finally:
        await b.aclose()


async def test_r254_a_finish_archidekt_answers_otherwise_is_named_in_plain_words(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = await linked(stack)
    try:
        csrf = await b.csrf("/collection")
        await b.http.post("/collection", data={"csrf": csrf, "action": "add", "name": "Opt"})
        ((rid, row),) = stack.ark.collections["alice"].items()
        client = stack.h.app.state.gateway.decks.client

        async def other(_token, rec, **_changes):
            return {**rec, "modifier": "Normal", "purchasePrice": None}

        monkeypatch.setattr(client, "collection_set", other)
        body = {"finish": "foil", "purchase_price": "3", "name": "Opt"}
        said = (await api(b, "POST", f"/collection/api/rows/{rid}", body)).json()["message"]
        assert "other values for: finish, price paid." in said
    finally:
        await b.aclose()
