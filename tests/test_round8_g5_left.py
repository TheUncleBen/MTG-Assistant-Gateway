from __future__ import annotations

from typing import Any

import pytest

from mtg_gateway import collection

from .conftest import Stack
from .test_browse_collection import NAV, import_list, linked
from .test_fixall_G5_binder import SUB, _rows, _seed, _undo
from .test_round8_g5_collection import _said as said_of


@pytest.mark.parametrize(("what", "reads_made"), [("added", 8), ("taken out", 6), ("both", 8)])
async def test_a_first_reading_has_every_card_when_the_binder_changes_on_archidekt_meanwhile(
    stack: Stack, monkeypatch: Any, what: str, reads_made: int
) -> None:
    b = await linked(stack)
    try:
        ids = sorted(_seed(stack, 7), reverse=True)
        monkeypatch.setattr(collection, "BINDER_PAGE_SIZE", 3)
        svc = stack.gw.collection
        real, reads = svc.client.collection_page, []

        async def slow(*a: Any, **kw: Any) -> Any:
            body = await real(*a, **kw)
            reads.append(kw.get("page"))
            if len(reads) == 1:
                rows = _rows(stack)
                if what != "taken out":
                    rows[max(rows) + 1] = {**rows[ids[3]], "id": max(rows) + 1}
                if what != "added":
                    del rows[ids[0]]
            return body

        monkeypatch.setattr(svc.client, "collection_page", slow)
        assert await stack.gw.prices.first_read(SUB)
        held = {r["id"] for r in svc.binder.listing(SUB, limit=99)["rows"]}
        assert held == set(_rows(stack)) and len(reads) == reads_made
    finally:
        await b.aclose()


async def test_a_reading_whose_count_never_fits_stops_when_it_reads_the_same_again(
    stack: Stack, monkeypatch: Any
) -> None:
    b = await linked(stack)
    try:
        _seed(stack, 2)
        svc = stack.gw.collection
        real, reads = svc.client.collection_page, []

        async def more(*a: Any, **kw: Any) -> Any:
            reads.append(1)
            return {**await real(*a, **kw), "count": 99}

        monkeypatch.setattr(svc.client, "collection_page", more)
        rows, complete = await svc.read_whole(SUB)
        assert {r["id"] for r in rows} == set(_rows(stack)) and complete and len(reads) == 2
    finally:
        await b.aclose()


@pytest.mark.parametrize(
    ("words", "instead"),
    [
        ("Foil Extended Art", "For a finish, use round brackets."),
        ("Showcase Etched Frame", "For a finish, use round brackets."),
        ("Extended Art", "To choose the printing, add its set and number."),
        ("borderless", "To choose the printing, add its set and number."),
        ("Ramp", ""),
        ("Showcase cards", ""),
        ("Foiling", ""),
        ("Foil fog", ""),
        ("Tin foil hats", ""),
        ("Need foil", ""),
        ("Retro", ""),
        ("Foil (Extended Art)", "For a finish, use round brackets."),
        ("Extended Art (Foil)", "For a finish, use round brackets."),
        ("Galaxyfoil", "For a finish, use round brackets."),
        ("Extended Art Foil", "For a finish, use round brackets."),
        ("Full Art Land", "To choose the printing, add its set and number."),
    ],
)
async def test_a_finish_or_treatment_read_as_a_category_is_named(
    stack: Stack, words: str, instead: str
) -> None:
    x = await linked(stack)
    try:
        sent = {"csrf": await x.csrf("/collection"), "action": "import", "text": f"1 Opt [{words}]\n"}
        r = await import_list(x, sent)
        said = said_of((await x.http.get(r.headers["location"], headers=NAV)).text)
        want = f"Added as Normal, because “{words}” in square brackets was read as a category: "
        assert (want in said) is bool(instead) and instead in said, said
        assert [r["modifier"] for r in stack.ark.collections["alice"].values()] == ["Normal"]
    finally:
        await x.aclose()


@pytest.mark.parametrize("tags", ["read", "not read"])
@pytest.mark.parametrize("action", ["dec", "remove"])
async def test_without_scripts_a_removal_says_so_and_has_an_undo(
    stack: Stack, monkeypatch: Any, action: str, tags: str
) -> None:
    b = await linked(stack)
    try:
        rid = _seed(stack, 1)[0]
        made = await b.http.get("/collection", headers=NAV)
        assert made.status_code == 200
        stack.ark.collection_tag_lists["alice"] = {9: {"id": 9, "name": "Trade binder", "color": "#112233"}}
        row = _rows(stack)[rid]
        row.update(quantity=1, purchasePrice=3.5, tags=[9], modifier="Foil")
        name = row["card"]["oracleCard"]["name"]
        svc = stack.gw.collection
        if tags == "not read":

            async def no_tags(_sub: str) -> Any:
                raise collection.CollectionError("unavailable", "No answer.")

            monkeypatch.setattr(svc, "tags", no_tags)
        sent = {"csrf": await b.csrf("/collection"), "action": action, "id": str(rid), "name": name}
        r = await b.http.post("/collection", data=sent)
        page = (await b.http.get(r.headers["location"], headers=NAV)).text
        assert f"“{name}” removed from your binder." in said_of(page) and rid not in _rows(stack)
        assert ("without its tags" in said_of(page)) is (tags == "not read")
        token = _undo(page)
        monkeypatch.undo()
        sent = {"csrf": await b.csrf("/collection"), "action": "bulk_restore", "token": token}
        r = await b.http.post("/collection", data=sent)
        assert "1 card is back" in said_of((await b.http.get(r.headers["location"], headers=NAV)).text)
        [back] = _rows(stack).values()
        assert (back["quantity"], float(back["purchasePrice"]), back["modifier"]) == (1, 3.5, "Foil")
        assert bool(back["tags"]) is (tags == "read")
    finally:
        await b.aclose()


@pytest.mark.parametrize("left", [True, False])
async def test_without_scripts_an_unsure_removal_has_an_undo_that_looks_first(
    stack: Stack, monkeypatch: Any, left: bool
) -> None:
    b = await linked(stack)
    try:
        rid = _seed(stack, 1)[0]
        row = _rows(stack)[rid]
        row["quantity"] = 1
        name = row["card"]["oracleCard"]["name"]
        svc = stack.gw.collection

        async def lost(_sub: str, rec: Any, *_a: Any, **_kw: Any) -> Any:
            if left:
                del _rows(stack)[rid]
            told = collection.CollectionError("unavailable", "This change may or may not be saved.")
            told.accepted = True
            raise told

        monkeypatch.setattr(svc, "_write_known", lost)
        sent = {"csrf": await b.csrf("/collection"), "action": "dec", "id": str(rid), "name": name}
        r = await b.http.post("/collection", data=sent)
        page = (await b.http.get(r.headers["location"], headers=NAV)).text
        assert "may or may not be saved" in said_of(page) and name in said_of(page)
        monkeypatch.undo()
        sent = {"csrf": await b.csrf("/collection"), "action": "bulk_restore", "token": _undo(page)}
        r = await b.http.post("/collection", data=sent)
        said = said_of((await b.http.get(r.headers["location"], headers=NAV)).text)
        assert ("1 card is back" if left else "never left your binder") in said, said
        assert len(_rows(stack)) == 1
    finally:
        await b.aclose()


@pytest.mark.parametrize("then", ["changes again", "fails"])
async def test_a_binder_that_is_never_read_in_one_state_is_not_kept(
    stack: Stack, monkeypatch: Any, then: str
) -> None:
    b = await linked(stack)
    try:
        like = _rows(stack)[_seed(stack, 1)[0]]
        _rows(stack).update({i: {**like, "id": i} for i in range(9000, 9040)})
        monkeypatch.setattr(collection, "BINDER_PAGE_SIZE", 3)
        svc = stack.gw.collection
        real, reads = svc.client.collection_page, []

        async def moving(*a: Any, **kw: Any) -> Any:
            if then == "fails" and len(reads) > 3:
                raise collection.ArchidektError("unavailable", "No answer.")
            body = await real(*a, **kw)
            reads.append(kw.get("page"))
            if kw.get("page") == 1:
                del _rows(stack)[max(_rows(stack))]
            return body

        monkeypatch.setattr(svc.client, "collection_page", moving)
        assert not await stack.gw.prices.first_read(SUB)
        assert stack.gw.prices.binder_unread(SUB)
    finally:
        await b.aclose()


async def test_a_first_reading_beside_a_long_import_or_many_removals_ends_with_every_card(
    stack: Stack, monkeypatch: Any
) -> None:
    b = await linked(stack)
    try:
        like = _rows(stack)[_seed(stack, 1)[0]]
        _rows(stack).update({i: {**like, "id": i} for i in range(9000, 9020)})
        monkeypatch.setattr(collection, "BINDER_PAGE_SIZE", 3)
        svc = stack.gw.collection
        real, reads = svc.client.collection_page, []

        async def busy(*a: Any, **kw: Any) -> Any:
            body = await real(*a, **kw)
            if kw.get("page_size") == 3 and not kw.get("card_name"):
                reads.append(kw.get("page"))
                if len(reads) % 4 == 0:
                    rid = max(_rows(stack))
                    await svc.remove(SUB, rid, name=_rows(stack)[rid]["card"]["oracleCard"]["name"])
            return body

        monkeypatch.setattr(svc.client, "collection_page", busy)
        assert await stack.gw.prices.first_read(SUB)
        held = {r["id"] for r in svc.binder.listing(SUB, limit=99)["rows"]}
        assert held == set(_rows(stack)) and len(reads) < 30
    finally:
        await b.aclose()
