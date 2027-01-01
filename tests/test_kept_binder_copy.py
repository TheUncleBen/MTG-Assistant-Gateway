from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from mtg_gateway.binder_prices import BinderStore
from mtg_gateway.db import Database

from .conftest import AUTO, Stack, stack_with
from .test_browse_collection import api
from .test_collection_page import _seed, linked
from .test_folder_move_delete import SUB
from .test_part_way import _bulk, _tag, _ticked, _undone

stack_options = stack_with(AUTO.but(scryfall=True))

READ: dict[str, Any] = {
    "id": 7,
    "name": "Opt",
    "scryfall_id": "s1",
    "quantity": 1,
    "tags": ["Trade"],
    "condition": "LP",
    "language": "JP",
    "finish": "foil",
    "purchase_price": 3.5,
}
EMPTY = {"tags": [], "condition": "", "language": "", "finish": "", "purchase_price": None}


def _kept(tmp_path: Path, row: dict[str, Any], **kw: Any) -> dict[str, Any]:
    db = Database(tmp_path / "b.sqlite")
    db.upsert_user("m1", email=None, name=None, preferred_username="m1", groups=[])
    store = BinderStore(db)
    store.replace("m1", [READ], complete=True)
    store.put("m1", row, **kw)
    (out,) = store.listing("m1")["rows"]
    db.close()
    return out


@pytest.mark.parametrize("field", EMPTY)
def test_a_value_the_change_emptied_is_emptied_in_the_kept_copy(tmp_path: Path, field: str) -> None:
    row = _kept(tmp_path, {**READ, field: EMPTY[field]}, named=(field,))
    assert row[field] == EMPTY[field]
    assert {k: row[k] for k in EMPTY if k != field} == {k: READ[k] for k in EMPTY if k != field}


def test_a_value_the_answer_left_out_is_kept(tmp_path: Path) -> None:
    row = _kept(tmp_path, {**READ, **EMPTY, "quantity": 2}, named=("quantity",))
    assert row["quantity"] == 2
    assert {k: row[k] for k in EMPTY} == {k: READ[k] for k in EMPTY}


def _copy(stack: Stack, rid: int) -> dict[str, Any]:
    return next(r for r in stack.gw.prices.binder.listing(SUB)["rows"] if r["id"] == rid)


async def test_removed_tags_leave_the_kept_copy_and_a_count_change_keeps_their_names(stack: Stack) -> None:
    b = await linked(stack)
    try:
        _seed(stack, 1)
        tid = _tag(stack, "trade")
        (rid,) = stack.ark.collections["alice"]
        stack.ark.collections["alice"][rid]["tags"] = [tid]
        assert await stack.gw.prices.first_read(SUB)
        assert _copy(stack, rid)["tags"] == ["trade"]
        csrf = await b.csrf("/collection")
        r = await api(b, "POST", f"/collection/api/rows/{rid}", {"delta": 1}, csrf=csrf)
        assert r.json()["ok"], r.text
        now = _copy(stack, rid)
        assert now["tags"] == ["trade"] and now["quantity"] == stack.ark.collections["alice"][rid]["quantity"]
        page = await _bulk(b, do="tags", sel=_ticked(stack))
        assert "Tags cleared on 1 card" in page
        assert stack.ark.collections["alice"][rid]["tags"] == []
        assert _copy(stack, rid)["tags"] == []
        stack.ark.collections["alice"][rid]["tags"] = [tid]
        page = await _bulk(b, do="remove", sel=_ticked(stack))
        assert "1 card is back" in await _undone(b, page)
        (back,) = stack.ark.collections["alice"]
        assert _copy(stack, back)["tags"] == ["trade"]
    finally:
        await b.aclose()
