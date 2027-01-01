from __future__ import annotations

import pytest

from mtg_gateway.scan.service import ScanError

from .conftest import Stack
from .test_companion import linked_browser
from .test_scan_pictures import post_picture

ITEMS = [{"name": "Sol Ring", "quantity": 1, "status": "not_found", "card": None}]
SUB = "user-1"


@pytest.fixture
async def member(stack: Stack):
    b = await linked_browser(stack)
    try:
        yield b
    finally:
        await b.aclose()


async def test_a_scan_is_not_saved_for_a_member_whose_data_was_deleted(stack: Stack, member) -> None:
    scan = stack.gw.scan
    kept = scan.new_session(SUB, "Box one", ITEMS, source="web")["id"]
    stack.gw.db.delete_member_data(SUB)
    with pytest.raises(ScanError, match="was deleted, so nothing was saved"):
        scan.new_session(SUB, "Box two", ITEMS, source="web")
    with pytest.raises(ScanError, match="No such scan session"):
        scan.update_session(SUB, kept, name="Box one again")
    assert scan.store.count() == 0


async def test_a_scan_deleted_while_it_is_saved_does_not_come_back(stack: Stack, member) -> None:
    scan = stack.gw.scan
    kept = scan.new_session(SUB, "Box one", ITEMS, source="web")["id"]
    row = scan.store.get(kept, SUB)
    assert row and scan.store.delete(kept, SUB)
    scan.store.get = lambda sid, sub: dict(row)
    try:
        with pytest.raises(ScanError, match="No such scan session"):
            scan.update_session(SUB, kept, name="Box one again")
    finally:
        del scan.store.get
    assert scan.store.count() == 0


async def test_a_kept_picture_is_not_stored_for_a_member_whose_data_was_deleted(
    stack: Stack, member, monkeypatch: pytest.MonkeyPatch
) -> None:
    from PIL import Image

    from mtg_gateway.scan import picture

    monkeypatch.setattr(picture, "decode_picture", lambda raw: Image.new("RGB", (4, 4)))
    monkeypatch.setattr(picture, "as_plain_jpeg", lambda im: stack.gw.db.delete_member_data(SUB) or b"jpg")
    r = await post_picture(member, "/scan/api/miss", b"x")
    assert stack.gw.scan.misses.count() == 0
    assert r.status_code == 404 and "was deleted, so nothing was saved" in r.json()["message"], r.text
