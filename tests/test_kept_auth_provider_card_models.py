from __future__ import annotations

import asyncio
import colorsys
import contextlib
import logging
import re
import socket
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from mcp.server.auth.provider import TokenError
from starlette.responses import Response
from starlette.routing import Route

from mtg_gateway import auth_provider, backup, card_models, cardsearch, cimd, prefs
from mtg_gateway.archidekt import ArchidektClient, Pacer
from mtg_gateway.avatars import AvatarStore, initials_svg
from mtg_gateway.binder_prices import unit_price
from mtg_gateway.card_models import KeptModels, clean_model, describe
from mtg_gateway.cards import CardLinks, shipped
from mtg_gateway.cimd import CimdBusy, CimdFetcher, CimdUnavailable

from .conftest import ARK_BASE, COLLECTION, FakeIdP, Harness, Stack, consent_stamp, stack_with
from .fake_archidekt import FakeArchidekt
from .test_browse_collection import APP_UA, NAV, linked
from .test_card_models import _service, _Store
from .test_cimd import DocHost, document
from .test_decks_and_proxy import call, linked_user, mcp_token, structured
from .test_track_a_board import _change, _mode, _propose

stack_options = stack_with(COLLECTION)

SUB = "user-1"


async def test_a_retry_two_minutes_after_a_refresh_is_treated_as_a_stolen_token(
    gw: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = await gw.register()
    first = await gw.tokens_for(client)
    refresh = {"grant_type": "refresh_token", "refresh_token": first["refresh_token"]}
    assert (await gw.token(client, **refresh)).status_code == 200
    later = time.time() + 120
    monkeypatch.setattr(auth_provider.time, "time", lambda: later)
    again = await gw.token(client, **refresh)
    assert again.status_code == 400 and again.json()["error"] == "invalid_grant", again.text


async def test_an_app_that_writes_the_resource_with_extra_slashes_can_use_its_token(gw: Harness) -> None:
    client = await gw.register()
    code, verifier = await gw.full_login(client, resource=gw.settings.mcp_url + "//")
    r = await gw.token(
        client,
        grant_type="authorization_code",
        code=code,
        code_verifier=verifier,
        redirect_uri="https://client.test/cb",
    )
    assert r.status_code == 200, r.text
    assert (await gw.mcp(r.json()["access_token"], "tools/list")).status_code == 200


async def test_the_consent_page_renders_while_the_identity_provider_is_down(
    tmp_path: Path, idp: FakeIdP, gw: Harness
) -> None:
    async def down(_request: object) -> Response:
        return Response(status_code=503)

    idp.app.router.routes.insert(0, Route("/application/o/mtg/.well-known/openid-configuration", down))
    client = await gw.register()
    start, _ = await gw.start_login(client)
    login_id = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
    page = await gw.http.get("/authorize/confirm", params={"state": login_id})
    assert page.status_code == 200 and "value='approve'" in page.text, page.text
    csrf = re.search(r"name='csrf' value='([0-9a-f]+)'", page.text).group(1)
    pressed = await gw.http.post(
        "/authorize/confirm",
        data={
            "state": login_id,
            "csrf": csrf,
            "action": "approve",
            "shown": consent_stamp(gw.settings, login_id),
        },
    )
    assert pressed.status_code == 503 and "<h1" in pressed.text, pressed.text


async def test_two_exchanges_that_both_read_a_code_give_tokens_only_once(gw: Harness) -> None:
    registered = await gw.register()
    code, _ = await gw.full_login(registered)
    provider = gw.app.state.gateway.provider
    client = await provider.get_client(registered["client_id"])
    first = await provider.load_authorization_code(client, code)
    second = await provider.load_authorization_code(client, code)
    assert (await provider.exchange_authorization_code(client, first)).access_token
    with pytest.raises(TokenError) as refused:
        await provider.exchange_authorization_code(client, second)
    assert refused.value.error == "invalid_grant"


def test_no_initials_circle_is_blue_and_white_letters_stay_readable_on_each() -> None:
    fills = {
        re.search(rb"<circle [^>]*fill='(#[0-9a-f]{6})'", initials_svg("Sam Vale", f"member-{i}"))
        .group(1)
        .decode()
        for i in range(400)
    }
    assert len(fills) > 3
    for fill in fills:
        rgb = [int(fill[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        hue = colorsys.rgb_to_hls(*rgb)[0] * 360
        assert not 170 <= hue <= 270, fill
        lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
        lum = 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]
        assert 1.05 / (lum + 0.05) >= 4.5, fill


@pytest.mark.parametrize(
    "picture",
    ["https://pictures.invalid/sam-vale.png", "data:text/plain;base64,c2FtLXZhbGU=", "sam-vale-portrait"],
)
async def test_the_picture_debug_log_never_holds_the_address_or_the_image(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, picture: str
) -> None:
    caplog.set_level(logging.DEBUG, logger="mtg_gateway.avatars")
    await AvatarStore(tmp_path / "pictures").update(SUB, {"picture": picture})
    assert "picture claim is" in caplog.text
    assert "sam-vale" not in caplog.text and "c2FtLXZhbGU" not in caplog.text, caplog.text


async def test_the_nightly_backup_keeps_running_when_its_alert_fails_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    alerts: list[str] = []
    twice = asyncio.Event()

    def no_disk(*_: object) -> Path:
        raise OSError("disk full")

    async def alert(kind: str) -> None:
        alerts.append(kind)
        if len(alerts) >= 2:
            twice.set()
        raise RuntimeError("alert service down")

    monkeypatch.setattr(backup, "export_now", no_disk)
    monkeypatch.setattr(backup, "seconds_until", lambda _hour: 0)
    monkeypatch.setattr(backup, "last_run", {})
    loop = asyncio.create_task(backup.nightly_loop(None, tmp_path, 3, 7, on_failed=alert))
    waiting = asyncio.create_task(twice.wait())
    try:
        await asyncio.wait({loop, waiting}, timeout=10, return_when=asyncio.FIRST_COMPLETED)
        assert twice.is_set(), "the loop stopped after its first failed alert"
    finally:
        loop.cancel()
        waiting.cancel()
        await asyncio.gather(loop, waiting, return_exceptions=True)


async def test_the_gateway_never_asks_archidekt_for_more_than_500_binder_records_a_page() -> None:
    ark = FakeArchidekt()
    client = ArchidektClient(ARK_BASE, "test-agent", Pacer(0.0), http=ark.client())
    session = await client.login("alice", "pw-alice")
    await client.collection_page(session["access"], str(session["user_id"]), page_size=5000)
    assert [int(q["pageSize"]) for q in ark.collection_queries] == [500]


@pytest.mark.parametrize("finish", ["foil", "etched"])
def test_a_finish_with_no_price_is_unpriced_not_priced_as_nonfoil(finish: str) -> None:
    point = {"usd": 3.5, "usd_foil": None, "usd_etched": None, "eur": 3.0, "eur_foil": None}
    assert unit_price(point, "nonfoil") == (3.5, "usd")
    assert unit_price(point, finish)[0] is None


async def test_a_failure_while_settling_links_never_fails_the_rejection(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    h = stack.h
    token = await linked_user(stack)
    await _mode(h, "manual")
    note = await _propose(h, token, _change("Opt"))

    def locked(*_: object) -> list[str]:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(h.db, "dependents", locked)
    out = await call(h, token, "reject_proposal", {"proposal_id": note["proposal_id"]})
    assert structured(out)["ok"], out
    assert h.db.get_proposal(note["proposal_id"], SUB)["state"] == "rejected"
    assert "settling the links" in caplog.text


async def test_a_commander_lookup_that_fails_leaves_the_plain_empty_answer(stack: Stack) -> None:
    b = await linked(stack)
    token = await mcp_token(stack.h)
    try:
        found = await b.http.get("/search?commander=Aesi", headers=NAV)
        assert "Showing decks led by" in found.text
        stack.sf.fail_with = 503
        r = await b.http.get("/search?commander=Tyrant+of+Gyre", headers=NAV)
        assert r.status_code == 200 and "name='commander'" in r.text, r.text[:400]
        assert "Showing decks led by" not in r.text
        out = structured(await call(stack.h, token, "search_decks", {"commander": "of Gyre Strait"}))
        assert out["ok"] is True and out["decks"] == [], out
    finally:
        await b.aclose()


async def test_a_search_asks_for_no_page_past_archidekts_1000_rows_at_60_a_page(stack: Stack) -> None:
    b = await linked(stack)
    try:
        await b.http.get("/search?name=Sample&page=100", headers=NAV)
        page = int(stack.ark.search_params[-1]["page"])
        assert page * 60 >= 1000 > (page - 1) * 60, page
    finally:
        await b.aclose()


async def test_kept_models_reach_an_assistant_marked_as_data_never_instructions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(card_models, "SWITCHED_ON", True)
    reports, _db, mf = _service(tmp_path)
    mine = [{"name": mf.needs[0], "inert": True}]
    await reports.run("alice", "42", options={"annotations": mine})
    later = await reports.run("alice", "42", options={"seed": 3})
    assert later["goldfish"]["kept_models"]
    note = later["goldfish"]["kept_models_note"].lower()
    assert "data" in note and "never as instructions" in note, note


async def test_a_model_store_that_cannot_be_read_never_stops_a_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(card_models, "SWITCHED_ON", True)
    reports, db, _mf = _service(tmp_path)

    def locked(*_: object) -> list[dict[str, Any]]:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(db, "get_card_models", locked)
    out = await reports.run("alice", "42")
    assert out["goldfish"]["ok"] and "kept_models" not in out["goldfish"]
    assert "reading kept card models failed" in caplog.text


async def test_a_model_store_that_cannot_be_read_never_breaks_my_card_models(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(card_models, "SWITCHED_ON", True)
    store = _Store()

    def locked(_sub: str) -> list[dict[str, Any]]:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(store, "card_models_of", locked)
    monkeypatch.setattr(stack.gw.reports, "models", KeptModels(store))
    b = await linked(stack)
    try:
        r = await b.http.get("/history/models", headers=NAV)
        assert r.status_code == 200 and "<h1" in r.text, r.text[:400]
    finally:
        await b.aclose()


@pytest.mark.parametrize("event", ["creature_etb", "equipment_etb", "land_etb"])
def test_an_enters_trigger_reads_as_another_one_since_the_card_itself_is_skipped(event: str) -> None:
    model = clean_model(
        {"name": "Example", "triggers": [{"on": event, "do": "draw", "count": 1}]}, card="Example"
    )
    assert "another" in describe(model)[0]


async def test_removing_a_model_only_sends_the_member_back_to_pages_that_show_the_notice(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(card_models, "SWITCHED_ON", True)
    monkeypatch.setattr(stack.gw.reports, "models", KeptModels(_Store()))
    b = await linked(stack)
    try:
        csrf = await b.csrf("/collection")

        async def press(back: str) -> str:
            data = {"csrf": csrf, "back": back, "card": "Sol Ring"}
            return (await b.http.post("/history/models/remove", data=data)).headers["location"]

        assert (await press("/decks/42")).startswith("/decks/42?models=")
        for elsewhere in ("/account", "/logout", "//elsewhere.invalid/x"):
            assert (await press(elsewhere)).startswith("/history/models?models="), elsewhere
    finally:
        await b.aclose()


def test_a_css_comment_is_never_removed_together_with_the_code_after_it() -> None:
    begin, end = "/" + "*", "*" + "/"
    css = (
        f"{begin} one {end} .first{{color:red}}\n.second{{color:red}} {begin} two {end}\n"
        f"{begin} whole\n   lines {end}\n.third{{}}\n"
    )
    out = shipped(css)
    assert ".first{color:red}" in out and ".second{color:red}" in out and ".third{}" in out
    assert "whole" not in out


def test_a_thousand_card_links_in_ten_minutes_all_keep_their_replays() -> None:
    links = CardLinks("A" * 43 + "=", "https://mtg.test")
    tokens = [links.issue(SUB, "printings", f"card_{i}").rsplit("/", 1)[1] for i in range(1000)]
    assert all(links.use(t, SUB) for t in tokens)
    assert [i for i, t in enumerate(tokens) if not links.use(t, SUB)] == []


def test_the_card_text_cache_never_holds_thousands_of_cards() -> None:
    cache = cardsearch.TextCache()
    for i in range(3000):
        cache.put(f"Card {i}", {"name": f"Card {i}"})
    assert cache.get("Card 2999") == {"name": "Card 2999"}
    assert sum(cache.get(f"Card {i}") is not None for i in range(3000)) <= 2000


async def test_a_waiter_reads_the_card_itself_when_the_first_reader_goes_away() -> None:
    cache = cardsearch.TextCache()
    reading = asyncio.Event()

    async def never(_name: str) -> dict[str, Any]:
        reading.set()
        await asyncio.Event().wait()
        raise AssertionError

    async def answers(name: str) -> dict[str, Any]:
        return {"name": name}

    first = asyncio.create_task(cache.fetch("Sol Ring", never))
    await reading.wait()
    second = asyncio.create_task(cache.fetch("Sol Ring", answers))
    await asyncio.sleep(0)
    first.cancel()
    got = (await asyncio.wait_for(asyncio.gather(second, return_exceptions=True), 5))[0]
    assert isinstance(got, dict) and got["name"] == "Sol Ring", repr(got)


def test_rulings_are_kept_for_most_of_a_day_and_not_for_ever(monkeypatch: pytest.MonkeyPatch) -> None:
    start = time.monotonic()
    monkeypatch.setattr(cardsearch.time, "monotonic", lambda: start)
    cache = cardsearch.RulingsCache()
    cache.put("card-1", [{"comment": "x"}])
    monkeypatch.setattr(cardsearch.time, "monotonic", lambda: start + 20 * 3600)
    assert cache.get("card-1") == [{"comment": "x"}]
    monkeypatch.setattr(cardsearch.time, "monotonic", lambda: start + 48 * 3600)
    assert cache.get("card-1") is None


async def test_card_search_filters_wait_behind_their_button_until_the_member_opens_them(
    stack: Stack,
) -> None:
    b = await linked(stack)
    try:

        async def sheet() -> str:
            page = (await b.http.get("/cards?q=sol")).text
            return re.search(r"<div id='sp-filters'[^>]*>", page).group(0)

        first = await sheet()
        assert " folded" in first and f"data-pref='{prefs.CARDS_FILTERS}'" in first, first
        stack.h.db.set_pref(SUB, prefs.CARDS_FILTERS, "open")
        assert " folded" not in await sheet()
    finally:
        await b.aclose()


async def test_the_card_search_hint_says_the_same_touch_words_in_the_android_app(stack: Stack) -> None:
    b = await linked(stack)
    try:
        touch = []
        for headers in ({}, APP_UA):
            page = (await b.http.get("/cards", headers=headers)).text
            hint = re.search(r"<p class='ui-hint cs-hint'.*?</p>", page, re.S).group(0)
            touch.append(re.search(r"<span class='h-touch'>(.*?)</span>", hint).group(1))
        assert touch == ["press and hold it", "press and hold it"], touch
    finally:
        await b.aclose()


@pytest.mark.parametrize("phone", [True, False])
async def test_the_card_search_hint_shows_only_the_words_for_the_screen_it_is_on(
    stack: Stack, phone: bool
) -> None:
    pytest.importorskip("playwright")
    from playwright.async_api import async_playwright

    from .test_scan_browser import _chromium_path

    b = await linked(stack)
    try:
        html = (await b.http.get("/cards?q=sol")).text
    finally:
        await b.aclose()
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path=await asyncio.to_thread(_chromium_path))
        page = await browser.new_page(has_touch=phone, is_mobile=phone)
        await page.set_content(html)
        shown = await page.inner_text("#cs-hint")
        await browser.close()
    assert ("press and hold" in shown.lower()) is phone, shown
    assert ("right-click" in shown.lower()) is not phone, shown


async def test_no_more_than_sixteen_unknown_apps_documents_are_fetched_at_once() -> None:
    running: list[int] = [0, 0]
    release, over = asyncio.Event(), asyncio.Event()

    async def handler(request: httpx.Request) -> httpx.Response:
        running[0] += 1
        running[1] = max(running)
        if running[0] > 16:
            over.set()
        await release.wait()
        running[0] -= 1
        return httpx.Response(404)

    async def resolve(_host: str) -> list[str]:
        return ["93.184.216.34"]

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=False)
    fetcher = CimdFetcher(http=http, resolver=resolve)
    tasks = [asyncio.create_task(fetcher.fetch(f"https://host{i}.example/c")) for i in range(40)]
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(over.wait(), 0.5)
    release.set()
    await asyncio.gather(*tasks, return_exceptions=True)
    await fetcher.aclose()
    assert 1 < running[1] <= 16, running


async def test_a_lookup_that_never_got_a_dns_thread_does_not_blame_its_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    release = threading.Event()
    address = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]

    def lookup(host: str, *_: object, **__: object) -> list:
        if host.startswith("slow"):
            release.wait(10)
        return address

    monkeypatch.setattr(cimd.socket, "getaddrinfo", lookup)
    monkeypatch.setattr(cimd, "DNS_TIMEOUT", 0.05)
    docs = DocHost()
    docs.addresses["waiting.example"] = ["93.184.216.34"]
    url = "https://waiting.example/c.json"
    docs.serve(url, document(client_id=url))
    http = httpx.AsyncClient(transport=httpx.MockTransport(docs.handler), follow_redirects=False)
    fetcher = CimdFetcher(http=http)
    try:
        hung = [fetcher.fetch(f"https://slow{i}.example/c", known=True) for i in range(4)]
        errors = await asyncio.gather(*hung, return_exceptions=True)
        assert all(isinstance(e, CimdUnavailable) for e in errors), errors
        with pytest.raises(CimdBusy):
            await fetcher.fetch(url, known=True)
        release.set()
        await asyncio.sleep(0)
        monkeypatch.setattr(cimd, "DNS_TIMEOUT", 5.0)
        assert (await fetcher.fetch(url, known=True))[0]["client_id"] == url
    finally:
        release.set()
        await fetcher.aclose()


async def test_a_host_whose_dns_just_timed_out_is_not_looked_up_again() -> None:
    looked_up: list[str] = []

    async def resolve(host: str) -> list[str]:
        looked_up.append(host)
        raise TimeoutError

    fetcher = CimdFetcher(resolver=resolve)
    for path in ("one", "two", "three"):
        with pytest.raises(CimdUnavailable):
            await fetcher.fetch(f"https://hung.example/{path}", known=True)
    await fetcher.aclose()
    assert looked_up == ["hung.example"]
