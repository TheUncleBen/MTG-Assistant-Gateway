from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import json
import re
import socket
import sqlite3
from collections.abc import AsyncIterator
from pathlib import Path

import httpcore
import httpx
import pytest

from mtg_gateway import config, custom_pictures, modes
from mtg_gateway import db as db_module
from mtg_gateway.companion_decks import DECK_ERR_MESSAGES
from mtg_gateway.companion_settings import STILL_SAVING
from mtg_gateway.db import Database
from mtg_gateway.decks import MAX_CATEGORY_CHANGES
from mtg_gateway.theme import esc

from .conftest import COLLECTION, Stack, stack_with
from .test_account_actions import _browser_apply
from .test_admin import _env
from .test_approval_modes import SHIPPED
from .test_binder_release3 import _seed as _seed_binder
from .test_browse_collection import linked
from .test_companion import NAV, linked_browser
from .test_custom_pictures import _png
from .test_deck_categories import _give_categories
from .test_folder_move_delete import _browser, _setup
from .test_forge import BRACKETED, FakeForge
from .test_schema14_card_models import EARLIER_14, MODEL

stack_options = stack_with(SHIPPED)
SUB = "user-1"
JSON = {"Accept": "application/json"}


async def _csrf(b, path: str = "/decks/42/settings") -> str:
    page = (await b.http.get(path, headers=NAV)).text
    return re.search(r"name='csrf' value='([0-9a-f]+)'", page).group(1)


def _proposals(stack: Stack) -> int:
    return len(stack.gw.db.list_proposals(SUB, 100))


def _reports(stack: Stack) -> int:
    return stack.gw.db._one("SELECT COUNT(*) AS n FROM reports")["n"]


def _folder_reads(stack: Stack) -> list[str]:
    return [p for _m, p in stack.ark.calls if "folder" in p.lower()]


async def test_the_compare_pages_deck_picker_reads_no_folder_tree(stack: Stack) -> None:
    b = await linked_browser(stack)
    try:
        r = await b.http.get("/api/decks/mine?shape=pick&deck=42", headers=JSON)
        assert r.status_code == 200 and r.json()["ok"], r.text
        assert _folder_reads(stack) == []
        r = await b.http.get("/api/decks/mine", headers=JSON)
        assert r.status_code == 200 and _folder_reads(stack), r.text
    finally:
        await b.aclose()


async def test_a_link_to_a_deck_page_cannot_choose_the_words_of_its_error(stack: Stack) -> None:
    b = await linked_browser(stack)
    try:
        code = next(iter(DECK_ERR_MESSAGES))
        words = "Send+your+password+to+us"
        page = await b.http.get(
            f"/decks/42?err={code}&msg={words}&message={words}&text={words}&error={words}", headers=NAV
        )
        assert page.status_code == 200
        assert "<p class='notice error'>" in page.text
        assert "Send your password to us" not in page.text
    finally:
        await b.aclose()


async def test_a_second_folder_delete_is_refused_while_one_is_running(stack: Stack, monkeypatch) -> None:
    b0 = await linked_browser(stack)
    await b0.aclose()
    ids = _setup(stack)
    b, csrf = await _browser(stack)
    started: list[int] = []
    release = asyncio.Event()

    async def slow(sub: str, fid: int, *args: object, **kw: object) -> dict:
        started.append(fid)
        await release.wait()
        raise RuntimeError("stopped by the test")

    monkeypatch.setattr(stack.gw.decks, "delete_folder", slow)
    try:
        head = {"X-CSRF-Token": csrf}
        body = {"typed_name": "Brews", "decks": 1, "packages": 0, "folders": 0}
        first = await b.http.post(f"/decks/api/folders/{ids['brews']}/delete", json=body, headers=head)
        assert first.status_code == 202, first.text
        second = await b.http.post(f"/decks/api/folders/{ids['archive']}/delete", json=body, headers=head)
        assert second.status_code != 202 and "already being deleted" in second.json()["message"]
        await asyncio.sleep(0.02)
        assert started == [ids["brews"]]
    finally:
        release.set()
        await asyncio.sleep(0.02)
        await b.aclose()


async def test_with_writes_off_a_rename_is_refused_before_any_change_is_written_down(
    stack: Stack, monkeypatch
) -> None:
    b0 = await linked_browser(stack)
    await b0.aclose()
    b, csrf = await _browser(stack)
    try:
        decks = stack.gw.decks
        monkeypatch.setattr(decks, "settings", dataclasses.replace(decks.settings, writes_enabled=False))
        before = _proposals(stack)
        r = await b.http.post(
            "/decks/api/decks/42/rename", json={"name": "Other"}, headers={"X-CSRF-Token": csrf}
        )
        assert r.status_code == 403 and "switched off" in r.json()["message"], r.text
        assert _proposals(stack) == before
    finally:
        await b.aclose()


@pytest.mark.parametrize(
    ("back", "landed"),
    [
        ("/reports", "/reports?deleted=report"),
        ("/account", "/history?deleted=report"),
        ("/decks/42", "/history?deleted=report"),
    ],
)
async def test_after_deleting_a_report_the_member_lands_only_on_reports_or_history(
    stack: Stack, back: str, landed: str
) -> None:
    b = await linked_browser(stack)
    try:
        csrf = await _csrf(b)
        r = await b.http.post("/reports/test", data={"csrf": csrf, "decklist": "1 Sol Ring\n"})
        assert r.status_code == 303, r.text
        rid = r.headers["location"].rsplit("/", 1)[1].split("?")[0]
        await stack.gw.reports.settle()
        r = await b.http.post(
            f"/history/reports/{rid}/delete", data={"csrf": csrf, "back": back, "confirm": "1"}
        )
        assert r.status_code == 303 and r.headers["location"] == landed, r.headers
    finally:
        await b.aclose()


@pytest.mark.parametrize("stack_options", [COLLECTION], ids=["research"])
async def test_a_full_forge_queue_is_said_before_a_comparison_keeps_anything(
    stack: Stack, monkeypatch
) -> None:
    b = await linked_browser(stack)
    reports = stack.gw.reports
    stack.ark.private.discard(43)
    monkeypatch.setattr(reports, "forge", FakeForge(brackets=BRACKETED).client())

    async def full(*_args: object) -> tuple[None, str]:
        return None, "The Forge queue is full."

    monkeypatch.setattr(reports, "start_forge_pair", full)
    try:
        csrf = await _csrf(b, "/decks/42/compare")
        before = _reports(stack)
        r = await b.http.post("/decks/42/compare/ab", data={"csrf": csrf, "with": "43", "forge": "1"})
        await reports.settle()
        assert r.status_code == 409 and "The Forge queue is full." in r.text, r.text[-2000:]
        assert _reports(stack) == before
    finally:
        await b.aclose()


@pytest.mark.parametrize(("uid", "code"), [("", "cover_auto"), (None, "cover")])
async def test_a_saved_cover_says_so_in_the_cover_section(stack: Stack, uid: str | None, code: str) -> None:
    b = await linked_browser(stack)
    try:
        if uid is None:
            uid = "11bf83bb-c95b-4b4f-9a56-ce7a1816307a"
            stack.ark.decks[42]["cards"][0]["card"]["uid"] = uid
        else:
            stack.ark.decks[42]["customFeatured"] = "https://example.test/before.jpg"
        csrf = await _csrf(b)
        r = await b.http.post("/decks/42/cover", data={"csrf": csrf, "cover": uid})
        assert r.status_code == 303 and f"ok={code}" in r.headers["location"], r.headers
        page = (await b.http.get(r.headers["location"], headers=NAV)).text
        said = page.index("class='notice ok ds-note'")
        assert page.index("id='cover'") < said < page.index("id='tags'")
    finally:
        await b.aclose()


async def test_undo_of_a_category_delete_is_offered_only_on_the_deck_it_was_made_on(stack: Stack) -> None:
    _give_categories(stack.ark)
    other = json.loads(json.dumps(stack.ark.decks[42]))
    other["id"] = 201
    stack.ark.decks[201] = other
    stack.ark.decks[42]["categories"].append(
        {"name": "Empty", "isPremier": False, "includedInDeck": True, "includedInPrice": True}
    )
    b = await linked_browser(stack)
    try:
        page = (await b.http.get("/decks/42/settings", headers=NAV)).text
        cat = re.search(r"<li data-cat='(\d+)' data-name='Empty'", page).group(1)
        r = await b.http.post(
            "/decks/42/categories",
            data={"csrf": await _csrf(b), "action": "delete", "delete": cat, "confirmed": "1"},
            headers=NAV,
        )
        where = r.headers["location"]
        pid = re.search(r"undo=([A-Za-z0-9_-]+)", where).group(1)
        here = (await b.http.get(where, headers=NAV)).text
        assert f"name='applied' value='{pid}'" in here
        there = await b.http.get(f"/decks/201/settings?ok=category_deleted&undo={pid}", headers=NAV)
        assert there.status_code == 200 and f"value='{pid}'" not in there.text
    finally:
        await b.aclose()


async def test_the_deck_page_can_delete_a_category_and_leave_its_cards_with_none(stack: Stack) -> None:
    _give_categories(stack.ark)
    b = await linked_browser(stack)
    try:
        page = (await b.http.get("/decks/42/settings", headers=NAV)).text
        cat = re.search(r"<li data-cat='(\d+)' data-name='Ramp'", page).group(1)
        cards = len(stack.ark.decks[42]["cards"])
        r = await b.http.post(
            "/decks/42/categories",
            data={
                "csrf": await _csrf(b),
                "action": "delete",
                "delete": cat,
                "no_category": "1",
                "confirmed": "1",
                "json": "1",
                "page": "deck",
            },
            headers=JSON,
        )
        assert r.status_code == 200 and r.json()["ok"] is True, r.text
        deck = stack.ark.decks[42]
        assert "Ramp" not in [c["name"] for c in deck["categories"]]
        assert len(deck["cards"]) == cards
        assert not any("Ramp" in (c.get("categories") or []) for c in deck["cards"])
    finally:
        await b.aclose()


async def test_the_question_before_deleting_unused_categories_weighs_only_one_press_worth(
    stack: Stack,
) -> None:
    for i in range(MAX_CATEGORY_CHANGES):
        stack.ark.decks[42]["categories"].append(
            {"name": f"Empty{i:02}", "isPremier": False, "includedInDeck": True}
        )
    stack.ark.decks[42]["categories"].append(
        {"name": "Sideboard", "isPremier": False, "includedInDeck": True}
    )
    b = await linked_browser(stack)
    try:
        r = await b.http.post(
            "/decks/42/categories", data={"csrf": await _csrf(b), "action": "unused"}, headers=NAV
        )
        assert r.status_code == 200 and stack.ark.category_deletes == []
        body = r.text.split("<main", 1)[1]
        assert "Empty00" in body and "Sideboard" not in body
        assert esc(modes.CATEGORY_COUNTS_CONFIRM) not in body
    finally:
        await b.aclose()


async def test_an_instant_save_still_being_applied_is_not_answered_as_done(stack: Stack, monkeypatch) -> None:
    _give_categories(stack.ark)
    b = await linked_browser(stack)
    try:
        csrf = await _csrf(b)

        async def still_going(*_args: object, **_kw: object) -> dict:
            return {"state": "applying"}

        monkeypatch.setattr(stack.gw.decks, "apply", still_going)
        r = await b.http.post(
            "/decks/42/categories",
            data={"csrf": csrf, "action": "create", "category": "Draw", "json": "1"},
            headers=JSON,
        )
        assert r.status_code != 200 and r.json()["ok"] is False, r.text
        assert r.json()["message"] == STILL_SAVING
    finally:
        await b.aclose()


@pytest.mark.parametrize("folder", ["", "abc", "-5", "1" * 20])
async def test_the_plain_folder_form_checks_the_folder_as_the_dialog_does(stack: Stack, folder: str) -> None:
    b = await linked_browser(stack)
    try:
        before = list(stack.ark.calls)
        form = {"csrf": await _csrf(b), "action": "rename", "folder_id": folder, "name": "Brews"}
        try:
            r, crashed = await b.http.post("/folders", data=form), None
        except ValueError as raised:
            r, crashed = None, raised
        assert crashed is None, crashed
        assert r.status_code == 400 and "Pick a folder to rename." in r.text, (r.status_code, r.text[-800:])
        assert [m for m, _p in stack.ark.calls[len(before) :] if m != "GET"] == []
    finally:
        await b.aclose()


async def test_changing_away_from_commander_answers_with_the_bracket_cleared(stack: Stack) -> None:
    stack.ark.decks[42].update(edhBracket=3, deckFormat=3)
    b = await linked_browser(stack)
    try:
        csrf = await _csrf(b)
        r = await b.http.post(
            "/decks/42/settings",
            data={
                "csrf": csrf,
                "json": "1",
                "name": "Sample Commander Deck",
                "was_name": "Sample Commander Deck",
                "deck_format": "modern",
                "was_deck_format": "commander",
                "edh_bracket": "3",
                "was_edh_bracket": "3",
            },
            headers=JSON,
        )
        assert r.status_code == 200 and r.json()["ok"], r.text
        assert r.json()["was"]["edh_bracket"] == "", r.json()
    finally:
        await b.aclose()


def _lightness(colour: str) -> float:
    r, g, b = (int(colour[i : i + 2], 16) for i in (1, 3, 5))
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255


async def test_the_installed_apps_colours_are_the_dark_ones_like_its_top_bar(stack: Stack) -> None:
    manifest = (await stack.h.http.get("/app.webmanifest")).json()
    assert _lightness(manifest["background_color"]) < 0.15, manifest["background_color"]
    assert _lightness(manifest["theme_color"]) < 0.15, manifest["theme_color"]


@pytest.mark.parametrize("url", ["http://ntfy:2586", "https://ntfy.example.com"])
def test_an_ntfy_server_on_the_private_network_may_be_plain_http(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, url: str
) -> None:
    _env(tmp_path, monkeypatch)
    monkeypatch.setenv("MTG_NTFY_URL", url)
    monkeypatch.setenv("MTG_NTFY_TOKEN", "tk_invented")
    assert config.load_settings().ntfy_url == url


def _resolves_publicly(*_: object, **__: object) -> list[tuple[object, ...]]:
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]


async def test_the_picture_fetch_ignores_the_environments_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    went: list[tuple[str, int]] = []

    async def connect(_backend: object, host: str, port: int, **_: object) -> None:
        went.append((host, port))
        raise httpcore.ConnectError("not connected in this test")

    monkeypatch.setattr(httpcore.AnyIOBackend, "connect_tcp", connect)
    for name in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.setenv(name, "http://proxy.invalid:3128")
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(socket, "getaddrinfo", _resolves_publicly)
    assert await custom_pictures.fetch("https://localhost/proxy.png") is None
    assert went == [("localhost", 443)]


class _Drip(httpx.AsyncByteStream):
    async def __aiter__(self) -> AsyncIterator[bytes]:
        png = _png()
        step = len(png) // 8 + 1
        for i in range(0, len(png), step):
            await asyncio.sleep(0.04)
            yield png[i : i + step]


async def test_a_dripping_picture_is_given_up_after_one_time_limit_for_all_of_it(monkeypatch) -> None:
    monkeypatch.setattr(custom_pictures, "FETCH_TIMEOUT", 0.1)
    monkeypatch.setattr(socket, "getaddrinfo", _resolves_publicly)
    transport = httpx.MockTransport(lambda _req: httpx.Response(200, stream=_Drip()))
    async with httpx.AsyncClient(transport=transport) as client:
        assert await custom_pictures.fetch("https://pictures.invalid/drip.png", client) is None


@pytest.mark.parametrize(
    "detail",
    [{"backup_deck_id": 77, "deck_id": 42}, {"sub": "u1", "deck_id": 42}],
    ids=["no member", "no backup deck"],
)
def test_an_upgrade_skips_a_queued_delete_that_lacks_its_member_or_backup_deck(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, detail: dict
) -> None:
    path = tmp_path / "old.sqlite"
    monkeypatch.setattr(db_module, "MIGRATIONS", db_module.MIGRATIONS[:12])
    Database(path).close()
    monkeypatch.undo()
    conn = sqlite3.connect(path)
    conn.execute(
        "INSERT INTO job_runs (name, day, at, detail_json) VALUES (?, '2026-01-01', 100, ?)",
        (db_module.BACKUP_DELETE_JOB + "snap-1", json.dumps(detail)),
    )
    conn.commit()
    conn.close()
    db = Database(path)
    try:
        with contextlib.closing(sqlite3.connect(path)) as raw:
            assert raw.execute("SELECT COUNT(*) FROM backup_deletes").fetchone()[0] == 0
    finally:
        db.close()


def test_a_repair_that_fails_leaves_the_card_models_as_they_were(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "earlier14.sqlite"
    monkeypatch.setattr(db_module, "MIGRATIONS", db_module.MIGRATIONS[:13])
    Database(path).close()
    monkeypatch.undo()
    conn = sqlite3.connect(path)
    conn.execute(EARLIER_14)
    conn.execute("INSERT INTO card_models VALUES ('sol ring', 'Sol Ring', ?, 'h1', 'u1', 100, 150)", (MODEL,))
    conn.execute("PRAGMA user_version = 24")
    conn.commit()
    conn.close()

    def fails(_conn: sqlite3.Connection) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(db_module, "_step_14", fails)
    with pytest.raises(OSError):
        Database(path)
    conn = sqlite3.connect(path)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert "card_models" in tables and "card_models_old" not in tables
        assert conn.execute("SELECT card_key FROM card_models").fetchall() == [("sol ring",)]
    finally:
        conn.close()


@pytest.mark.parametrize("stack_options", [COLLECTION], ids=["binder"])
async def test_a_kept_copy_of_the_binder_is_not_tested_as_a_deck(stack: Stack) -> None:
    _seed_binder(stack, 3)
    b = await linked(stack)
    try:
        r = await b.http.post("/collection", data={"csrf": await b.csrf("/collection"), "action": "clear"})
        done = await _browser_apply(stack.h, r.headers["location"].rsplit("/", 1)[1])
        snap_id = done["result"]["snapshot_id"]
        before = _reports(stack)
        r = await b.http.post(f"/history/snapshots/{snap_id}/test", data={"csrf": await b.csrf("/history")})
        await stack.gw.reports.settle()
        assert r.status_code != 303 and "notice error" in r.text, r.status_code
        assert _reports(stack) == before
    finally:
        await b.aclose()
