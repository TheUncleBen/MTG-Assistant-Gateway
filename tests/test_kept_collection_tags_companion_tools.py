from __future__ import annotations

import asyncio
import csv
import io
import json
import logging
import random
import re
import socket
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
from PIL import Image

from mtg_gateway import custom_pictures
from mtg_gateway.config import load_settings

from .conftest import COLLECTION, FakeIdP, Harness, Stack, make_settings, running, stack_with
from .test_approval_modes import _set_mode
from .test_backup_and_config import _write_secrets
from .test_binder_release3 import _rows, _seed, _tags
from .test_browse_collection import NAV, api, linked
from .test_decks_and_proxy import Browser, call, mcp_token, structured
from .test_forge import BRACKETED, FakeForge
from .test_history_page import store_report
from .test_navigation_speed import _deck_reads
from .test_reports_browser import FORGE_DONE

stack_options = stack_with(COLLECTION)


def _reads_fail_after(stack: Stack, monkeypatch: pytest.MonkeyPatch, method: str, prefix: str) -> None:
    answer: Callable[[httpx.Request], httpx.Response] = stack.ark.transport.handler

    def handle(request: httpx.Request) -> httpx.Response:
        out = answer(request)
        if request.method == method and request.url.path.startswith(prefix):
            stack.ark.fail_collection_reads = True
        return out

    monkeypatch.setattr(stack.ark.transport, "handler", handle)


async def test_saving_scanned_cards_to_the_binder_removes_the_scan_that_drafted_them(stack: Stack) -> None:
    b = await linked(stack)
    try:
        token = await mcp_token(stack.h)
        for name, left in (("manual save", True), ("scan save", False)):
            saved = structured(
                await call(stack.h, token, "save_scan_session", {"name": name, "text": "1 Sol Ring"})
            )
            sid = saved["id"]
            csrf = await b.csrf("/collection")
            body = {
                "items": [{"name": "Sol Ring"}],
                "source": "manual" if left else "scan",
                "scan_session": sid,
            }
            r = await api(b, "POST", "/collection/api/add", body, csrf=csrf)
            assert r.status_code == 200 and r.json()["added"], r.text
            listed = structured(await call(stack.h, token, "list_scan_sessions"))
            assert (name in str(listed)) is left, listed
    finally:
        await b.aclose()


async def test_an_apply_whose_read_back_fails_is_not_reported_verified(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = await linked(stack)
    await b.aclose()
    token = await mcp_token(stack.h)
    await _set_mode(stack.h, "auto")
    p = structured(await call(stack.h, token, "propose_collection_changes", {"add": [{"name": "Sol Ring"}]}))
    assert p["ok"], p
    _reads_fail_after(stack, monkeypatch, "POST", "/api/collection/v2/")
    out = structured(await call(stack.h, token, "apply_proposal", {"proposal_id": p["proposal_id"]}))
    assert stack.ark.fail_collection_reads and _rows(stack)
    assert out["result"]["verified"] is False, out
    assert "read the binder back" in str(out["result"]["mismatches"]), out


async def test_a_tag_filter_over_a_binder_past_the_read_cap_says_how_many_entries_it_really_read(
    stack: Stack,
) -> None:
    tags = _tags(stack, "Trade")
    _seed(stack, 20_001, tags=[tags["Trade"]])
    b = await linked(stack)
    try:
        stack.ark.collection_queries.clear()
        page = (await b.http.get("/collection?tag=Trade", headers=NAV)).text
        whole = [q for q in stack.ark.collection_queries if int(q.get("pageSize", "0")) >= 500]
        read = sum(int(q["pageSize"]) for q in whole)
        assert 0 < read < 20_001
        assert f"the tagged cards among your newest {read:,}." in page
    finally:
        await b.aclose()


async def test_an_entry_takes_a_tag_name_exactly_as_long_as_the_tag_lists_allow(stack: Stack) -> None:
    longest, too_long = "t" * 32, "t" * 33
    _tags(stack, longest)
    rid, *_ = _seed(stack, 1)
    b = await linked(stack)
    await b.aclose()
    token = await mcp_token(stack.h)
    for name, ok in ((longest, True), (too_long, False)):
        change = {"action": "create", "name": name[:-1] + "u"}
        made = structured(
            await call(
                stack.h,
                token,
                "propose_list_change",
                {"which_list": "collection_tags", "changes": [change]},
            )
        )
        assert made["ok"] is ok, made
        got = structured(
            await call(stack.h, token, "propose_collection_changes", {"tag": [{"id": rid, "tags": [name]}]})
        )
        assert got["ok"] is ok, got
        assert ok or "at most 32 characters" in got["message"], got


async def test_no_link_to_one_of_the_sites_own_pages_opens_a_new_tab(stack: Stack) -> None:
    b = Browser(stack.h)
    own: dict[str, str] = {}
    try:
        await b.login("/account")
        for path in ("/", "/decks", "/collection", "/proposals", "/history", "/activity", "/account"):
            r = await b.http.get(path, headers=NAV)
            for tag in re.findall(r"<a\b[^>]*>", r.text):
                if href := re.search(r"href=['\"](/(?!/)[^'\"]*)", tag):
                    own[tag] = href.group(1)
    finally:
        await b.aclose()
    assert "/account/details/archidekt" in own.values(), own
    assert [tag for tag in own if "_blank" in tag] == []


async def test_search_suggestions_answer_at_once_while_the_deck_list_is_still_being_read(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = await linked(stack)
    gate = asyncio.Event()
    answer = stack.ark.transport.handler

    async def held(request: httpx.Request) -> httpx.Response:
        await asyncio.wait_for(gate.wait(), 30)
        return answer(request)

    def handle(request: httpx.Request):
        return held(request) if request.url.path == "/api/decks/v3/" else answer(request)

    monkeypatch.setattr(stack.ark.transport, "handler", handle)
    try:
        first = await asyncio.wait_for(b.http.get("/api/decks/names"), 2)
        assert first.json() == {"ok": True, "decks": []}
        gate.set()
        for _ in range(100):
            later = (await b.http.get("/api/decks/names")).json()["decks"]
            if later:
                break
            await asyncio.sleep(0.02)
        assert "42" in [d["id"] for d in later]
    finally:
        gate.set()
        await b.aclose()


async def test_a_report_shows_a_card_of_unknown_type_by_its_name_alone(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = await linked(stack)
    try:
        gw = stack.h.app.state.gateway
        monkeypatch.delitem(stack.sf.by_name("Cultivate"), "type_line")
        for name in ("Cultivate", "Sol Ring"):
            await gw.scan.scryfall.named(name)
        store_report(gw.db, "user-1", "rep_types")
        forge = {**FORGE_DONE, "not_played": ["Cultivate", "Sol Ring"]}
        with gw.db.tx() as c:
            c.execute(
                "UPDATE reports SET forge_json = ?, forge_state = 'done' WHERE id = 'rep_types'",
                (json.dumps(forge),),
            )
        page = (await b.http.get("/history/reports/rep_types")).text
        assert re.search(r"<span class='t'>Sol Ring</span><span class='s'>[^<]*Artifact", page)
        assert "<span class='t'>Cultivate</span></span>" in page
    finally:
        await b.aclose()


@pytest.mark.parametrize("query", ["shape=home", "shape=deck&deck_id=42"])
async def test_once_the_shown_reports_have_ended_the_running_mark_leads_to_the_report(
    stack: Stack, query: str
) -> None:
    b = await linked(stack)
    try:
        store_report(stack.h.app.state.gateway.db, "user-1", "rep_ended")
        got = (await b.http.get(f"/history/running?{query}&ids=rep_ended")).json()
        assert got["live"] is False
        assert "href='/history/reports/rep_ended'" in got["html"], got
    finally:
        await b.aclose()


async def test_a_category_sent_twice_keeps_settings_open_and_the_delete_press_is_refused(
    stack: Stack,
) -> None:
    spare = {"id": 990001, "name": "Spare", "isPremier": False, "includedInDeck": True}
    stack.ark.decks[42]["categories"] += [dict(spare), dict(spare)]
    b = await linked(stack)
    try:
        page = await b.http.get("/decks/42/settings", headers=NAV)
        assert page.status_code == 200, page.text[:300]
        assert "id='catunused'" in page.text
        csrf = await b.csrf("/decks/42/settings")
        r = await b.http.post("/decks/42/categories", data={"csrf": csrf, "action": "unused"})
        assert "is listed twice" in r.text, (r.status_code, r.text[:300])
        assert stack.ark.category_deletes == []
    finally:
        await b.aclose()


async def test_play_on_edhplay_uses_the_deck_the_page_just_read(stack: Stack) -> None:
    b = await linked(stack)
    try:
        assert (await b.http.get("/decks/42", headers=NAV)).status_code == 200
        reads = _deck_reads(stack)
        r = await b.http.get("/decks/42/edhplay.json")
        assert r.status_code == 200 and r.json()["ok"], r.text
        assert _deck_reads(stack) == reads
    finally:
        await b.aclose()


async def test_a_downloaded_deck_csv_names_its_columns_as_archidekts_export_does(stack: Stack) -> None:
    archidekt = (
        "Quantity,Name,Finish,Condition,Date Added,Language,Purchase Price,Tags,Edition Name,"
        "Edition Code,Multiverse Id,Scryfall ID,MTGO ID,Collector Number,Types"
    ).split(",")
    b = await linked(stack)
    try:
        r = await b.http.get("/decks/42/export.csv")
        assert r.status_code == 200, r.text[:300]
        header = next(csv.reader(io.StringIO(r.text)))
    finally:
        await b.aclose()
    shared = {"Quantity", "Name", "Finish", "Edition Code", "Collector Number", "Scryfall ID", "Types"}
    assert shared <= set(archidekt) and shared <= set(header), header


async def test_the_goldfish_page_opens_when_the_saved_solo_test_cannot_be_read(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = await linked(stack)
    try:
        asked: list[str] = []

        def broken(sub: str, deck_id: str) -> None:
            asked.append(deck_id)
            raise ValueError("damaged report")

        monkeypatch.setattr(stack.h.app.state.gateway.reports, "newest_forge_solo", broken)
        r = await b.http.get("/decks/42/goldfish", headers=NAV)
        assert asked == ["42"]
        assert r.status_code == 200 and "Sample Commander Deck" in r.text
    finally:
        await b.aclose()


async def test_a_stack_that_sets_no_scopes_gets_the_refresh_token_membership_checks_need(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, idp: FakeIdP
) -> None:
    _write_secrets(tmp_path, monkeypatch)
    monkeypatch.delenv("MTG_OIDC_SCOPES", raising=False)
    settings = make_settings(tmp_path / "gw", oidc_scopes=load_settings().oidc_scopes)
    async with running(Harness(settings, idp)) as h:
        await mcp_token(h)
        (grant,) = h.db.idp_grants_for("user-1")
        assert grant["refresh_enc"] != ""


async def test_an_untouched_forge_run_is_short_at_five_games_at_most_for_a_slow_machine(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    reports = stack.h.app.state.gateway.reports
    fake = FakeForge(brackets=BRACKETED)
    monkeypatch.setattr(reports, "forge", fake.client())
    token = await mcp_token(stack.h)
    await call(stack.h, token, "whoami", {})
    b = await linked(stack)
    await b.aclose()
    ask = {"deck_ref": "42", "forge": True, "simulate": False}
    out = structured(await call(stack.h, token, "run_deck_report", ask))
    assert out["ok"], out
    await asyncio.wait_for(reports.starts_settled(), 5)
    assert fake.started and all(1 <= job["games"] <= 5 for job in fake.started), fake.started


def test_every_variable_the_release_notes_call_gone_is_warned_about_when_left_in_a_stack(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    notes = (Path(__file__).resolve().parents[1] / "CHANGELOG.md").read_text(encoding="utf-8")
    release = notes.split("## [0.7.45]", 1)[1]
    gone = release.split("**These are now only on the Settings page**", 1)[1]
    gone = gone.split("**Every feature is on unless", 1)[0]
    never_read_or_still_read = {"MTG_IMAGE", "MTG_SECRETS_DIR", "MTG_FORGE_URL", "MTG_SERVER_NAME"}
    never_read_or_still_read.add("MTG_SCAN_ART_ENABLED")
    names = set(re.findall(r"`(MTG_[A-Z0-9_]*[A-Z0-9])`", gone)) - never_read_or_still_read
    assert "MTG_ALLOWED_HOSTS" in names and len(names) > 30, names
    _write_secrets(tmp_path, monkeypatch)
    for name in names:
        monkeypatch.setenv(name, "1")
    with caplog.at_level(logging.WARNING, logger="mtg_gateway.config"):
        load_settings()
    warned = {r.getMessage().split(" ", 1)[0] for r in caplog.records}
    assert names - warned == set()


def _picture_web(data: bytes) -> tuple[list[str], httpx.AsyncClient]:
    seen: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, content=data)

    return seen, httpx.AsyncClient(transport=httpx.MockTransport(handle))


def _resolves_to(monkeypatch: pytest.MonkeyPatch, *addresses: str) -> None:
    def found(host: str, port: int, *args: object, **kwargs: object) -> list[tuple]:
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, port)) for a in addresses]

    monkeypatch.setattr(socket, "getaddrinfo", found)


async def test_a_full_size_custom_card_redraw_of_500_by_700_is_small_enough_to_show(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    noise = Image.frombytes("RGBA", (500, 700), random.Random(7).randbytes(500 * 700 * 4))
    png = io.BytesIO()
    noise.save(png, "PNG")
    _resolves_to(monkeypatch, "93.184.215.14")
    monkeypatch.setattr(custom_pictures, "_KEPT", OrderedDict())
    seen, http = _picture_web(png.getvalue())
    async with http:
        got = await custom_pictures.fetch("https://pictures.example/redraw.png", http)
    assert len(png.getvalue()) > 1_300_000 and len(seen) == 1
    assert got is not None and got[1] == "image/png"


@pytest.mark.parametrize(
    "addresses",
    [("93.184.215.14", "10.0.0.5"), ("127.0.0.1", "93.184.215.14"), ("169.254.169.254",)],
)
async def test_a_picture_host_with_any_address_that_is_not_public_is_never_asked(
    monkeypatch: pytest.MonkeyPatch, addresses: tuple[str, ...]
) -> None:
    monkeypatch.setattr(custom_pictures, "_KEPT", OrderedDict())
    seen, http = _picture_web(b"\x89PNG\r\n\x1a\n" + b"0" * 32)
    async with http:
        _resolves_to(monkeypatch, *addresses)
        assert await custom_pictures.fetch("https://pictures.example/a.png", http) is None
        assert seen == []
        _resolves_to(monkeypatch, "93.184.215.14")
        assert await custom_pictures.fetch("https://pictures.example/a.png", http) is not None
