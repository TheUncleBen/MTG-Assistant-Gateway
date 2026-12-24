from __future__ import annotations

import asyncio
import gzip
import re
from pathlib import Path
from typing import Any

import pytest
from cryptography.fernet import Fernet

from mtg_gateway.config import ConfigError, load_settings
from mtg_gateway.reports_page import PAGE as REPORTS_PAGE

from .conftest import Stack, stack_with
from .test_backup_and_config import _write_secrets
from .test_companion import COMPANION, NAV, linked_browser
from .test_deck_categories import _give_categories
from .test_deck_categories_page import POST as CATEGORIES_POST
from .test_deck_categories_page import _form, _ids
from .test_history_page import store_report
from .test_page_compression import _raw
from .waits import open_page

stack_options = stack_with(COMPANION)

SETTINGS = "/decks/42/settings"
CROWD = 30


def _sub(stack: Stack) -> str:
    return stack.gw.db._one("SELECT sub FROM users", ())["sub"]


def _csrf(page: str) -> str:
    return re.search(r"name='csrf' value='([0-9a-f]+)'", page).group(1)


async def test_a_deck_keeps_its_older_tests_in_history_however_busy_other_decks_are(stack: Stack) -> None:
    b = await linked_browser(stack)
    try:
        sub = _sub(stack)
        store_report(stack.h.db, sub, "rep_old", taken_at=1_700_000_000)
        for i in range(CROWD):
            store_report(stack.h.db, sub, f"rep_other{i}", deck_id="43", taken_at=1_700_100_000 + i)
        page = (await b.http.get("/history?deck_id=42&type=tests", headers=NAV)).text
        assert "/history/reports/rep_old'" in page
        assert "rep_other" not in page
    finally:
        await b.aclose()


async def test_the_deleted_notice_is_the_pages_own_words_never_the_address(stack: Stack) -> None:
    b = await linked_browser(stack)
    try:
        page = (await b.http.get("/history?deleted=report", headers=NAV)).text
        assert "The report was deleted." in page
        page = (await b.http.get("/history?deleted=see+elsewhere.example", headers=NAV)).text
        assert "elsewhere.example" not in page.split("<main", 1)[1]
    finally:
        await b.aclose()


async def test_a_report_page_says_why_no_games_started_from_a_code_never_the_address(stack: Stack) -> None:
    b = await linked_browser(stack)
    try:
        store_report(stack.h.db, _sub(stack), "rep_more")
        page = (await b.http.get("/history/reports/rep_more?more=queue", headers=NAV)).text
        assert "class='notice warn'" in page
        page = (await b.http.get("/history/reports/rep_more?more=see+elsewhere.example", headers=NAV)).text
        assert "elsewhere.example" not in page.split("<main", 1)[1]
    finally:
        await b.aclose()


async def test_a_second_look_at_a_report_waits_for_the_deck_read_already_under_way(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = await linked_browser(stack)
    gate = asyncio.Event()
    reads: list[str] = []
    real = stack.gw.decks.read_page_deck
    kept = stack.gw.decks.kept_page_deck
    looked = asyncio.Event()

    def noting(sub: str, deck_id: str):
        looked.set()
        return kept(sub, deck_id)

    async def held(sub: str, deck_id: str):
        reads.append(deck_id)
        await gate.wait()
        return await real(sub, deck_id)

    monkeypatch.setattr(stack.gw.decks, "page_deck_seconds", 0)
    monkeypatch.setattr(stack.gw.decks, "read_page_deck", held)
    monkeypatch.setattr(stack.gw.decks, "kept_page_deck", noting)
    try:
        store_report(stack.h.db, _sub(stack), "rep_wait")
        page = (await b.http.get("/history/reports/rep_wait", headers=NAV)).text
        assert "data-changes-url=" in page
        looked.clear()
        second = asyncio.create_task(b.http.get("/history/reports/rep_wait/changes"))
        await asyncio.wait_for(looked.wait(), 5.0)
        gate.set()
        assert (await second).status_code == 200
        assert reads == ["42"]
    finally:
        gate.set()
        await b.aclose()


async def test_a_later_look_at_a_report_reads_the_deck_again(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = await linked_browser(stack)
    reads: list[str] = []
    real = stack.gw.decks.read_page_deck

    async def counted(sub: str, deck_id: str):
        reads.append(deck_id)
        return await real(sub, deck_id)

    monkeypatch.setattr(stack.gw.decks, "page_deck_seconds", 0)
    monkeypatch.setattr(stack.gw.decks, "read_page_deck", counted)
    try:
        store_report(stack.h.db, _sub(stack), "rep_twice")
        for n in (1, 2):
            r = await b.http.get("/history/reports/rep_twice/changes")
            assert r.status_code == 200 and len(reads) == n, reads
    finally:
        await b.aclose()


@pytest.mark.parametrize("own", [True, False])
async def test_a_tested_list_can_be_put_back_only_onto_the_members_own_deck(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, own: bool
) -> None:
    b = await linked_browser(stack)
    monkeypatch.setattr(stack.gw.decks, "page_deck_seconds", 0)
    try:
        r = await b.http.post("/decks/42/report", data={"csrf": await b.csrf("/decks/42")})
        rid = r.headers["location"].split("?")[0].rsplit("/", 1)[1]
        await stack.gw.reports.settle()
        deck = stack.ark.decks[42]
        deck["cards"] = [c for c in deck["cards"] if c["card"]["oracleCard"]["name"] != "Acidic Slime"]
        if not own:
            deck["owner"] = {"username": "amy"}
        changes = (await b.http.get(f"/history/reports/{rid}/changes")).text
        assert "The deck has changed since this test:" in changes, changes
        assert (f"action='/history/reports/{rid}/restore'" in changes) is own
    finally:
        await b.aclose()


async def test_a_switched_off_control_points_at_a_reason_that_is_on_the_page(stack: Stack) -> None:
    stack.ark.decks[42]["deckFormat"] = 1
    b = await linked_browser(stack)
    try:
        page = (await b.http.get(SETTINGS, headers=NAV)).text
        control = re.search(r"<select id='edh_bracket'[^>]*>", page).group(0)
        assert " disabled" in control, control
        why = re.search(r"aria-describedby='([^']+)'", control).group(1)
        reason = re.search(rf"id='{why}'[^>]*>(.*?)</p>", page)
        assert reason and "Commander only" in reason.group(1), why
    finally:
        await b.aclose()


async def test_a_refused_settings_form_comes_back_with_its_boxes_unticked_and_its_old_baseline(
    stack: Stack,
) -> None:
    stack.ark.decks[42].update(private=True, unlisted=True)
    b = await linked_browser(stack)
    try:
        page = (await b.http.get(SETTINGS, headers=NAV)).text
        assert re.search(r"name='private' value='1' checked", page)
        was = dict(re.findall(r"<input type='hidden' name='(was_[a-z_]+)' value='([^']*)'>", page))
        form = {
            **was,
            "was_name": "Name when opened",
            "csrf": _csrf(page),
            "name": "x" * 500,
            "description": "",
            "deck_format": was["was_deck_format"],
        }
        r = await b.http.post(SETTINGS, data=form, headers=NAV)
        assert r.status_code == 400, r.status_code
        assert re.search(r"<input id='private' type='checkbox' name='private' value='1'>", r.text)
        assert "<input type='hidden' name='was_name' value='Name when opened'>" in r.text
        assert stack.ark.updates == []
    finally:
        await b.aclose()


async def test_a_refused_category_save_keeps_the_decks_values_as_its_baseline(stack: Stack) -> None:
    _give_categories(stack.ark)
    b = await linked_browser(stack)
    try:
        page = (await b.http.get(SETTINGS, headers=NAV)).text
        ids = _ids(page)
        data = _form(page, ids, **{f"name_{ids['Ramp']}": "commander"})
        r = await b.http.post(
            CATEGORIES_POST, data={"csrf": _csrf(page), "action": "save", **data}, headers=NAV
        )
        assert r.status_code == 400
        assert f"name='name_{ids['Ramp']}' value='commander'" in r.text
        assert f"name='was_name_{ids['Ramp']}' value='Ramp'" in r.text
    finally:
        await b.aclose()


@pytest.mark.parametrize("inside", [False, True])
async def test_the_backup_folder_is_no_destination_unless_the_deck_already_sits_in_it(
    stack: Stack, inside: bool
) -> None:
    stack.ark.folders["alice"] = [
        {"id": 501, "name": "Brews", "private": False},
        {"id": 503, "name": "MTG Gateway Backups", "private": True},
    ]
    if inside:
        stack.ark.deck_folder[42] = 503
    b = await linked_browser(stack)
    try:
        page = (await b.http.get(SETTINGS, headers=NAV)).text
        options = page.split("name='folder_id'")[1].split("</select>")[0]
        assert "value='501'" in options
        assert ("value='503' selected" in options) is inside
        assert ("MTG Gateway Backups" in options) is inside
    finally:
        await b.aclose()


async def test_the_reports_page_reads_the_full_summaries_of_the_shown_page_only(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = await linked_browser(stack)
    asked: list[list[str]] = []
    real = stack.gw.reports.summaries

    def recording(sub: str, ids: list[str]):
        asked.append(list(ids))
        return real(sub, ids)

    monkeypatch.setattr(stack.gw.reports, "summaries", recording)
    try:
        for i in range(REPORTS_PAGE + 4):
            store_report(stack.h.db, _sub(stack), f"rep_{i:02d}", taken_at=1_700_000_000 + i)
        r = await b.http.get("/reports", headers=NAV)
        assert r.status_code == 200
        assert asked and max(len(ids) for ids in asked) == REPORTS_PAGE, [len(i) for i in asked]
    finally:
        await b.aclose()


async def test_a_scripts_json_goes_out_uncompressed_even_to_a_browser_that_takes_gzip(stack: Stack) -> None:
    b = await linked_browser(stack)
    try:
        headers = {"Accept": "application/json", "Accept-Encoding": "gzip"}
        r = await _raw(b, "/api/decks/mine", headers)
        assert r.status_code == 200 and "content-encoding" not in r.headers
        assert len(r.content) > 1024
        page = await _raw(b, "/decks", {"Accept": "text/html", "Accept-Encoding": "gzip"})
        assert page.headers["content-encoding"] == "gzip" and gzip.decompress(page.content)
    finally:
        await b.aclose()


def test_a_secret_put_straight_into_the_environment_is_never_taken_as_the_secret(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_secrets(tmp_path, monkeypatch)
    assert load_settings().fernet_key
    monkeypatch.setenv("MTG_FERNET_KEY_FILE", Fernet.generate_key().decode().replace("/", "_"))
    with pytest.raises(ConfigError, match="MTG_FERNET_KEY_FILE"):
        load_settings()


NAME_BOX = """() => { const e = document.querySelector('#ds-main #name');
  return [e.getBoundingClientRect().height, e.scrollHeight - e.clientHeight,
          e.scrollWidth - e.clientWidth]; }"""


def test_a_long_deck_name_shows_whole_and_a_new_categorys_button_stays_beside_its_name(
    tmp_path: Path,
) -> None:
    pytest.importorskip("playwright")
    from .test_deck_menu_browser import Server

    server = Server(tmp_path)
    server.start()
    try:
        _check_the_name_and_the_new_category(server)
    finally:
        server.stop()


def _check_the_name_and_the_new_category(server: Any) -> None:
    from playwright.sync_api import sync_playwright

    from .test_deck_menu_browser import _chromium, _page

    _chromium()
    sid = server.sign_in_and_link()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 390, has_touch=True)
        open_page(page, f"{server.base}{SETTINGS}")
        one_line = page.evaluate(NAME_BOX)[0]
        server.ark.decks[42]["name"] = "Aesi And The Very Long Tides Of The Deep Sea Monsters Returned"
        server.app.state.gateway.decks.page_deck_seconds = 0
        open_page(page, f"{server.base}{SETTINGS}")
        height, below, beside = page.evaluate(NAME_BOX)
        assert height > one_line * 1.3 and below <= 1 and beside <= 1, (one_line, height, below, beside)
        page.set_viewport_size({"width": 720, "height": 860})
        name = page.locator("#newcat").bounding_box()
        button = page.locator("#catnew button.btn").bounding_box()
        switches = page.locator("#catnew .ds-sw").bounding_box()
        assert abs((name["y"] + name["height"] / 2) - (button["y"] + button["height"] / 2)) < 4
        assert button["x"] >= name["x"] + name["width"]
        assert switches["y"] >= max(name["y"] + name["height"], button["y"] + button["height"]) - 1
        assert not errors, errors
        browser.close()
