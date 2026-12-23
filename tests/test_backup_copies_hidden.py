from __future__ import annotations

import httpx

from mtg_gateway.archidekt import is_backup_name
from mtg_gateway.archidekt_csv import parse_export, to_deck_json
from mtg_gateway.decks import mark_gone

from .conftest import COLLECTION, Stack, stack_with
from .fake_archidekt import FIXTURE
from .test_browse_collection import NAV, api, linked

stack_options = stack_with(COLLECTION)


def test_mark_gone_judges_only_what_the_list_can_know() -> None:
    def snaps() -> list[dict]:
        return [
            {"deck_id": "42", "backup_deck_id": "100", "taken_at": 1000},
            {"deck_id": "43", "backup_deck_id": None, "taken_at": 1000},
            {"deck_id": "44", "backup_deck_id": "101", "taken_at": 2000},
        ]

    listed = {"ids": {"42", "44"}, "read_at": 1500.0}
    a, b, c = mark_gone(snaps(), listed)
    assert a.get("backup_gone") and not a.get("deck_gone")
    assert b.get("deck_gone") and not b.get("backup_gone")
    assert not c.get("deck_gone") and not c.get("backup_gone")
    assert not any(x.get("deck_gone") or x.get("backup_gone") for x in mark_gone(snaps(), None))


def test_backup_names_are_recognised() -> None:
    assert is_backup_name("Sample Commander Deck (backup 2026-10-01 10:00 UTC)")
    assert not is_backup_name("Sample Commander Deck")
    assert not is_backup_name("Backup plans (my deck)")


async def test_backup_copies_leave_the_lists_and_show_under_history(stack: Stack) -> None:
    b = await linked(stack)
    ark = stack.ark
    try:
        cards = parse_export(FIXTURE.read_text(encoding="utf-8"))
        ark.decks[77] = to_deck_json(
            cards[:10],
            deck_id=77,
            name="Sample Commander Deck (backup 2026-10-01 10:00 UTC)",
            owner="alice",
            updated_at="2026-10-01T10:00:00Z",
        )
        ark.users["alice"]["decks"].append(77)
        r = await api(
            b,
            "POST",
            "/api/v1/proposals",
            {
                "kind": "edit",
                "deck_id": "42",
                "changes": [{"action": "add", "card_name": "Cultivate", "quantity": 1}],
                "apply": True,
            },
        )
        assert r.status_code == 201 and r.json()["result"]["result"].get("backup_deck_id"), r.text
        copy_id = r.json()["result"]["result"]["backup_deck_id"]
        page = await b.http.get("/decks", headers=NAV)
        assert page.status_code == 200
        assert "Sample Commander Deck" in page.text and "(backup 2026-10-01" not in page.text
        assert f"/decks/{copy_id}'" not in page.text
        assert "2 backup copies made before changes are kept out of this list" in page.text
        assert "/history#backups" in page.text
        home = await b.http.get("/", headers=NAV)
        assert "(backup " not in home.text
        mine = (await b.http.get("/api/decks/mine?shape=list")).json()
        assert all(not is_backup_name(d["name"]) and d["id"] != copy_id for d in mine["decks"])
        listed = (await b.http.get("/api/v1/decks")).json()
        ids = {d["id"] for d in listed["decks"]}
        assert "42" in ids and "77" not in ids and copy_id not in ids
        hist = await b.http.get("/history", headers=NAV)
        assert hist.status_code == 200 and "Backup copies on Archidekt</h2>" in hist.text
        assert hist.text.split("id='backups'")[1].count("<div class='tr'>") == 2
        assert f"https://archidekt.com/decks/{copy_id}'" in hist.text
        assert "https://archidekt.com/decks/77'" in hist.text
        assert "copy of <a href='/decks/42'>Sample Commander Deck</a>" in hist.text
        own = await b.http.get("/history?deck_id=42", headers=NAV)
        assert own.text.split("id='backups'")[1].count("<div class='tr'>") == 2
        other = await b.http.get("/history?deck_id=43", headers=NAV)
        assert "Backup copies on Archidekt" not in other.text
        filtered = await b.http.get("/history?type=snapshots", headers=NAV)
        assert "Backup copies on Archidekt" not in filtered.text
    finally:
        await b.aclose()


async def test_history_reconciles_with_what_is_still_on_archidekt(stack: Stack) -> None:
    b = await linked(stack)
    ark, svc = stack.ark, stack.h.app.state.gateway.decks
    try:
        r = await api(
            b,
            "POST",
            "/api/v1/proposals",
            {
                "kind": "edit",
                "deck_id": "42",
                "changes": [{"action": "add", "card_name": "Cultivate", "quantity": 1}],
                "apply": True,
            },
        )
        assert r.status_code == 201, r.text
        copy_id = r.json()["result"]["result"]["backup_deck_id"]
        snap_id = (await b.http.get("/api/v1/decks/42/history")).json()["snapshots"][0]["snapshot_id"]
        restore_form = f"name='snapshot_id' value='{snap_id}'"
        hist = await b.http.get("/history", headers=NAV)
        copy_url = f"https://archidekt.com/decks/{copy_id}"
        assert (
            hist.text.split("id='backups'")[1].count("<div class='tr'>") == 1
            and f" data-backup='{copy_url}'" in hist.text
        )
        assert restore_form in hist.text
        opened = (await b.http.get(f"/history?open=s-{snap_id}", headers=NAV)).text
        assert f"href='{copy_url}'" in opened and "Backup copy on Archidekt</a>" in opened

        del ark.decks[int(copy_id)]
        svc.deck_lists.fresh = 0
        ark.calls.clear()
        hist = await b.http.get("/history", headers=NAV)
        assert "Backup copies on Archidekt" not in hist.text and "data-backup=" not in hist.text
        opened = (await b.http.get(f"/history?open=s-{snap_id}", headers=NAV)).text
        assert "Backup copy on Archidekt</a>" not in opened
        assert "its backup copy is no longer on Archidekt" in hist.text
        assert restore_form in hist.text
        reads = [p for m, p in ark.calls if m == "GET"]
        assert all(p.startswith("/api/decks/v3/") for p in reads), reads
        csrf = await b.csrf("/history")
        r = await b.http.post("/history/restore", data={"csrf": csrf, "snapshot_id": snap_id})
        assert r.status_code == 303 and r.headers["location"].startswith("/proposals/")

        del ark.decks[42]
        hist = await b.http.get("/history", headers=NAV)
        assert "Deleted on Archidekt" in hist.text and restore_form not in hist.text
        r = await b.http.post("/history/restore", data={"csrf": csrf, "snapshot_id": snap_id})
        assert r.status_code == 400
        assert "Deck 42 is no longer on your Archidekt account" in r.text and "Nothing was changed" in r.text
    finally:
        await b.aclose()


GONE_GROUP = "<optgroup label='No longer on Archidekt'>"
UNREADABLE_OWNER_ROWS = {
    "owner missing": lambda row: {k: v for k, v in row.items() if k != "owner"},
    "owner renamed": lambda row: {**{k: v for k, v in row.items() if k != "owner"}, "creator": row["owner"]},
    "owner null": lambda row: {**row, "owner": None},
    "owner fields null": lambda row: {**row, "owner": {"id": None, "username": None}},
    "owner fields renamed": lambda row: {**row, "owner": {"userId": 7, "name": "alice"}},
    "owner filter ignored": lambda row: {**row, "owner": {"id": 999, "username": "someone"}},
}


async def test_history_marks_nothing_gone_when_the_deck_list_cannot_be_trusted(stack: Stack) -> None:
    b = await linked(stack)
    ark, svc = stack.ark, stack.h.app.state.gateway.decks
    try:
        r = await api(
            b,
            "POST",
            "/api/v1/proposals",
            {
                "kind": "edit",
                "deck_id": "42",
                "changes": [{"action": "add", "card_name": "Cultivate", "quantity": 1}],
                "apply": True,
            },
        )
        assert r.status_code == 201, r.text
        snap_id = (await b.http.get("/api/v1/decks/42/history")).json()["snapshots"][0]["snapshot_id"]
        restore_form = f"name='snapshot_id' value='{snap_id}'"
        real_row = ark._listing_row
        svc.deck_lists.fresh = 0
        for shape, change in UNREADABLE_OWNER_ROWS.items():
            ark._listing_row = lambda d, change=change: change(real_row(d))
            hist = await b.http.get("/history", headers=NAV)
            assert hist.status_code == 200, shape
            assert "The deck is no longer on Archidekt." not in hist.text, shape
            assert "no longer on Archidekt (deleted there)" not in hist.text, shape
            assert GONE_GROUP not in hist.text, shape
            assert restore_form in hist.text, shape
            assert "<option value='42'>" in hist.text, shape
        ark._listing_row = real_row
        orig = ark.transport.handler
        ark.transport.handler = lambda req: (
            httpx.Response(503, json={"detail": "down"}) if req.url.path == "/api/decks/v3/" else orig(req)
        )
        svc.deck_lists.drop(stack.h.app.state.gateway.db._one("SELECT sub FROM users", ())["sub"])
        hist = await b.http.get("/history", headers=NAV)
        assert hist.status_code == 200
        assert "The deck is no longer on Archidekt." not in hist.text and GONE_GROUP not in hist.text
        assert restore_form in hist.text
    finally:
        await b.aclose()


async def test_a_report_on_someone_elses_deck_is_not_called_gone(stack: Stack) -> None:
    from .test_history_page import store_report

    b = await linked(stack)
    gw = stack.h.app.state.gateway
    try:
        sub = gw.db._one("SELECT sub FROM users", ())["sub"]
        store_report(gw.db, sub, "rep_other", deck_id="43", deck_name="Amy's deck")
        hist = await b.http.get("/history", headers=NAV)
        assert hist.status_code == 200
        assert GONE_GROUP not in hist.text
        assert "<option value='43'>Amy&#x27;s deck</option>" in hist.text
    finally:
        await b.aclose()


async def test_a_deck_in_the_backup_folder_listed_by_folder_id_only_stays_out(stack: Stack) -> None:
    b = await linked(stack)
    ark = stack.ark
    real_row = ark._listing_row
    folder = stack.h.app.state.gateway.decks.settings.archidekt_backup_folder
    cards = parse_export(FIXTURE.read_text(encoding="utf-8"))
    ark.decks[77] = to_deck_json(cards[:10], deck_id=77, name="Old list", owner="alice")
    ark.users["alice"]["decks"].append(77)
    ark.folders["alice"] = [{"id": 5001, "name": folder, "private": True}]
    ark.deck_folder[77] = 5001

    def row(d: dict) -> dict:
        out = real_row(d)
        out.pop("parentFolderName")
        return out

    ark._listing_row = row
    try:
        ids = {d["id"] for d in (await b.http.get("/api/v1/decks")).json()["decks"]}
        assert "42" in ids and "77" not in ids, ids
    finally:
        ark._listing_row = real_row
        await b.aclose()


async def test_a_backup_folder_deck_stays_out_of_the_list_as_last_read(stack: Stack) -> None:
    b = await linked(stack)
    ark = stack.ark
    real_row = ark._listing_row
    decks = stack.h.app.state.gateway.decks
    cards = parse_export(FIXTURE.read_text(encoding="utf-8"))
    ark.decks[77] = to_deck_json(cards[:10], deck_id=77, name="Old list", owner="alice")
    ark.users["alice"]["decks"].append(77)
    ark.folders["alice"] = [{"id": 5001, "name": decks.settings.archidekt_backup_folder, "private": True}]
    ark.deck_folder[77] = 5001

    def row(d: dict) -> dict:
        out = real_row(d)
        out.pop("parentFolderName")
        return out

    ark._listing_row = row
    try:
        r = await b.http.get("/decks")
        assert r.status_code == 200 and "Old list" not in r.text, r.text
        decks.deck_lists.drop("user-1")
        decks.folder_trees.drop("user-1")
        ark.inject = [(429, "60")]
        r = await b.http.get("/decks")
        assert r.status_code == 200 and "this is how it was" in r.text, r.text
        assert "Old list" not in r.text
        held = decks.last_deck_list("user-1")
        assert held is not None and [d["name"] for d in held] == ["Sample Commander Deck"], held
    finally:
        ark._listing_row = real_row
        await b.aclose()
