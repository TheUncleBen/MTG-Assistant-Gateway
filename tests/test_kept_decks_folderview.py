from __future__ import annotations

import asyncio
import copy
import html
import json
import re
import sqlite3
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

from mtg_gateway import dbwait, folderview, formatting, guide, history_view, home, theme
from mtg_gateway.archidekt import Deck, parse_deck
from mtg_gateway.db import Database
from mtg_gateway.decks import DeckError, clean_target, commander_surprise, normalise_cards
from mtg_gateway.export_formats import to_mtgo_dek, to_plain
from mtg_gateway.forge import ForgeClient, start_run

from .conftest import ARK_BASE, Stack, stack_with
from .fake_archidekt import FakeArchidekt
from .test_approval_modes import SHIPPED
from .test_companion import linked_browser
from .test_decks_and_proxy import call, linked_user, structured
from .test_folder_view import INFO, ROOT, ROWS
from .test_forge import DECK_TEXT, FakeForge
from .test_history_page import store_report
from .test_lists_page import _member, _post, _seed
from .test_page_reads import RELOAD

stack_options = stack_with(SHIPPED)


def _fake_deck() -> dict[str, Any]:
    request = httpx.Request("GET", f"{ARK_BASE}/decks/42/")
    return FakeArchidekt().transport.handler(request).json()


def test_only_a_card_that_became_a_commander_is_flagged_after_a_write() -> None:
    led = parse_deck(_fake_deck())
    body = _fake_deck()
    for entry in body["cards"]:
        entry["categories"] = [c for c in entry.get("categories") or [] if c != "Commander"]
    headless: Deck = parse_deck(body)
    row: dict[str, Any] = {"rows": []}
    assert commander_surprise(row, headless, led)
    assert commander_surprise(row, led, headless) == []


@pytest.mark.parametrize(
    "link", ["example.test/decks/123", "example.test:443/decks/123", "www.example.test/123"]
)
def test_a_link_to_another_host_is_refused_even_without_a_scheme(link: str) -> None:
    assert clean_target("archidekt.com/decks/123") == "123"
    with pytest.raises(DeckError, match="archidekt.com"):
        clean_target(link)


async def test_an_app_the_gateway_cannot_place_is_told_to_show_the_review_link(stack: Stack) -> None:
    token = await linked_user(stack)
    args = {"deck_id": "42", "changes": [{"action": "add", "card_name": "Arcane Signet"}]}
    p = structured(await call(stack.h, token, "propose_deck_changes", args))
    assert p["ok"] and p["state"] == "pending", p
    assert p["next_step"].startswith("Show the user this diff and the review link"), p


@pytest.mark.parametrize(
    "given",
    [
        {"csv_text": 'Quantity,Name,Category\n1,"Arcane\nSignet","Mana\nrocks"\n'},
        {"json_text": json.dumps([{"name": "Arcane\nSignet", "categories": ["Mana\nrocks"]}])},
    ],
    ids=["csv", "json"],
)
def test_a_newline_inside_an_imported_name_never_splits_it(given: dict[str, str]) -> None:
    [card] = normalise_cards(**given)
    assert card["name"] == "Arcane Signet" and card["categories"] == ["Mana rocks"]


def test_two_printings_of_a_name_are_one_card_to_a_game_client() -> None:
    body = _fake_deck()
    first = next(e for e in body["cards"] if "Commander" not in (e["categories"] or []))
    other = copy.deepcopy(first)
    other["id"] = 987654
    other["card"]["edition"] = {**other["card"].get("edition", {}), "editioncode": "zzz"}
    body["cards"].append(other)
    deck = parse_deck(body)
    name = first["card"]["oracleCard"]["name"]
    total = sum(c.quantity for c in deck.main_cards if c.name == name)
    assert len({c.set_code for c in deck.main_cards if c.name == name}) == 2
    assert [line for line in to_plain(deck).splitlines() if line.endswith(f" {name}")] == [f"{total} {name}"]
    assert to_mtgo_dek(deck).count(f'Name="{name}"') == 1


@pytest.mark.parametrize("filters", [{"colors": "G"}, {"fmt": "commander"}], ids=["colour", "format"])
def test_a_colour_or_format_filter_searches_every_folder(filters: dict[str, str]) -> None:
    deep = {**ROWS[3], "colors": {"G": 4}, "format_name": "commander"}
    level = folderview.arrange([deep], INFO, folder_id=None, q="", order="name", **filters)
    assert [d["name"] for d in level.decks] == [deep["name"]]


def _level(folder_id: int) -> folderview.Level:
    return folderview.arrange(ROWS, INFO, folder_id=folder_id, q="", order="name")


def test_a_folder_tiles_menu_button_stays_outside_its_link() -> None:
    page = folderview.level_html(_level(ROOT), covers=None, q="", view="grid", order="name")
    links = re.findall(r"<a [^>]*>.*?</a>", page, re.S)
    assert "class='kebab'" in page and links
    assert not any("<button" in link for link in links)


def test_a_page_that_draws_its_own_way_back_gets_a_list_without_one() -> None:
    level = _level(11)
    parent = f"href='{html.escape(folderview.level_href(10, order='name'))}'"
    args: dict[str, Any] = {"covers": None, "q": "", "view": "grid", "order": "name"}
    assert parent in folderview.level_html(level, **args)
    assert parent not in folderview.level_html(level, crumb=False, **args)


def test_the_decks_heading_is_hidden_only_in_a_folder_without_folders() -> None:
    def heading(folder_id: int) -> str:
        page = folderview.level_html(
            _level(folder_id), covers=None, q="", view="grid", order="name", crumb=False
        )
        return re.search(r"<h3 id='fv-decks'[^>]*>", page).group(0)

    assert "sr-only" in heading(11)
    assert "sr-only" not in heading(10)


async def test_a_forge_client_with_its_own_transport_never_looks_names_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    looked: list[str] = []

    async def getaddrinfo(host: str, port: int, **_kw: object) -> list:
        looked.append(host)
        return []

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", getaddrinfo)
    assert await FakeForge().client().copies() == []
    assert looked == []


async def test_a_background_job_waits_for_the_write_lock_after_forge_answers(tmp_path: Path) -> None:
    db = Database(tmp_path / "w.sqlite")
    other = sqlite3.connect(tmp_path / "w.sqlite", isolation_level=None)
    client: ForgeClient = FakeForge().client()

    async def job() -> dict[str, Any]:
        with dbwait.job(db):
            return await client.health()

    other.execute("BEGIN IMMEDIATE")
    try:
        task = asyncio.create_task(job())
        done, _ = await asyncio.wait({task}, timeout=0.1)
        assert not done
    finally:
        other.execute("ROLLBACK")
        other.close()
    assert (await asyncio.wait_for(task, 5))["status"] == "ok"


async def test_a_deck_without_a_commander_is_not_sent_to_play_commander_precons() -> None:
    fake = FakeForge()
    section = await start_run(fake.client(), "1 Sol Ring\n59 Plains\n", "Sixty", games=5)
    assert section["state"] == "failed" and "Commander" in section["error"]
    assert fake.started == []
    assert (await start_run(fake.client(), DECK_TEXT, "Liesa", games=5))["state"] == "running"


def test_a_document_with_an_op_it_cannot_place_is_written_as_plain_text() -> None:
    bold = {"insert": "ramp", "attributes": {"bold": True}}

    def doc(middle: dict) -> str:
        return json.dumps({"ops": [{"insert": "Great "}, middle, {"insert": " deck\n"}]})

    assert formatting.keep_formatting(doc(bold), "Great ramp deck now")
    assert formatting.keep_formatting(doc({**bold, "retain": 1}), "Great ramp deck now") is None


def test_new_words_after_linked_text_get_no_link_or_formatting() -> None:
    marks = {"bold": True, "link": "https://example.test/guide"}
    old = json.dumps({"ops": [{"insert": "the guide", "attributes": marks}, {"insert": "\n"}]})
    kept = formatting.keep_formatting(old, "the guide is new")
    assert kept
    ops = json.loads(kept[0])["ops"]
    assert [op["insert"] for op in ops if op.get("attributes")] == ["the guide"]


async def test_an_archived_thread_shows_no_reply_box(stack: Stack, monkeypatch: pytest.MonkeyPatch) -> None:
    real = stack.ark.transport.handler

    def archived(request: httpx.Request) -> httpx.Response:
        response = real(request)
        if request.url.path.endswith("/comments/700002/"):
            return httpx.Response(200, json={**response.json(), "archived": True})
        return response

    b = await _member(stack)
    try:
        assert "<form class='newcomment'" in (await b.http.get("/forum/thread/700001")).text
        monkeypatch.setattr(stack.ark.transport, "handler", archived)
        page = (await b.http.get("/forum/thread/700002")).text
        assert "<h1>Best mana rocks?</h1>" in page and "<form class='newcomment'" not in page
    finally:
        await b.aclose()


async def test_a_thread_opened_twice_in_a_row_is_read_from_archidekt_only_once(stack: Stack) -> None:
    b = await _member(stack)
    try:
        stack.ark.calls.clear()
        for _ in range(2):
            assert (await b.http.get("/forum/thread/700002")).status_code == 200
        assert stack.ark.calls.count(("GET", "/api/comments/700002/")) == 1
    finally:
        await b.aclose()


async def test_contest_entries_are_read_on_contest_threads_only(stack: Stack) -> None:
    stack.ark.forum_threads[700007] = {
        "title": "Deck contest",
        "section": "General",
        "type": 7,
        "owner": "amy",
    }
    b = await _member(stack)
    try:
        asked = {}
        for tid in (700007, 700002):
            stack.ark.calls.clear()
            assert (await b.http.get(f"/forum/thread/{tid}")).status_code == 200
            asked[tid] = [path for _m, path in stack.ark.calls if "contest" in path.lower()]
        assert asked[700007] and asked[700002] == []
    finally:
        await b.aclose()


async def test_the_health_check_asks_both_services_at_once(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = asyncio.Event(), asyncio.Event()

    class Probe:
        def __init__(self, mine: asyncio.Event, other: asyncio.Event) -> None:
            self.mine, self.other = mine, other

        async def healthy(self) -> bool:
            self.mine.set()
            try:
                await asyncio.wait_for(self.other.wait(), 1)
            except TimeoutError:
                return False
            return True

    monkeypatch.setattr(stack.gw, "mf_proxy", Probe(first, second))
    monkeypatch.setattr(stack.gw.reports, "forge", Probe(second, first))
    assert (await stack.h.http.get("/healthz")).json() == {"status": "ok"}


def test_the_app_guide_never_says_to_add_the_site_to_a_home_screen() -> None:
    facts: dict[str, Any] = {"site": "Gateway", "writes_enabled": True, "has_collection": True}
    assert "to your home screen from the browser" in guide.guide_body(**facts)
    assert "to your home screen from the browser" not in guide.guide_body(**facts, app=True)


def test_the_guide_says_a_deck_is_deleted_only_from_its_review_page() -> None:
    page = guide.guide_body(site="Gateway", writes_enabled=True, has_collection=True)
    cells = [c for c in re.findall(r"<p>(.*?)</p>", page, re.S) if "on the review page" in c and " only" in c]
    table = next(c for c in cells if c.startswith("You press Apply"))
    assert "deleting a deck, only on the review page" in table
    assert any("deleting a deck" in c for c in cells if c.startswith("<strong>Always your own press"))


async def test_an_old_link_to_a_heading_inside_a_topic_still_finds_its_topic(stack: Stack) -> None:
    contents = (await stack.h.http.get("/guide")).text
    found = re.search(r"<script[^>]*id='guide-anchors'[^>]*>(.*?)</script>", contents, re.S)
    anchors = json.loads(found.group(1))
    assert anchors.get("how-export-deck") == "how-export"
    assert "id='how-export-deck'" in (await stack.h.http.get("/guide/how-export")).text


@pytest.mark.parametrize("enough", [True, False])
def test_a_win_rate_is_shown_only_once_there_are_enough_games(enough: bool) -> None:
    win = {"enough": enough, "rate": 0.5, "games": 4}
    said = " ".join(history_view.result_words({"headline": {"win": win}}))
    assert "4" in said
    assert ("50%" in said) is enough


async def _history(stack: Stack, reports: list[dict[str, Any]], cookies: dict[str, str] | None = None) -> str:
    b = await linked_browser(stack)
    try:
        sub = stack.gw.db._one("SELECT sub FROM users", ())["sub"]
        for i, report in enumerate(reports):
            store_report(stack.gw.db, sub, f"rep_{i}", **report)
        for name, value in (cookies or {}).items():
            b.http.cookies.set(name, value)
        r = await b.http.get("/history")
        assert r.status_code == 200, r.text
        return r.text
    finally:
        await b.aclose()


async def test_a_report_with_no_priced_card_shows_no_zero_price_in_history(stack: Stack) -> None:
    page = await _history(
        stack,
        [
            {"stats": {"price_total": 0}, "goldfish": None},
            {"stats": {"price_total": 310.0}, "goldfish": None},
        ],
    )
    assert "$310" in page
    assert not re.search(r"\$0\b", page)


async def test_a_deck_name_with_markup_is_escaped_in_history(stack: Stack) -> None:
    name = "<img src=x onerror=boo>"
    page = await _history(stack, [{"deck_name": name}])
    assert html.escape(name) in page and name not in page


async def test_history_is_grouped_by_the_members_days_not_utc_days(stack: Stack) -> None:
    midnight = (int(time.time()) // 86400 - 5) * 86400
    page = await _history(
        stack,
        [{"taken_at": midnight - 1800}, {"taken_at": midnight + 1800}],
        cookies={"mtg_tzo": "120"},
    )
    assert re.findall("\u00a0·\u00a0(\\d+)", page) == ["2"]


def test_a_test_still_running_shows_the_turning_ring() -> None:
    one = {"report_id": "rep_a", "deck_id": "42", "deck_name": "Liesa", "progress": "2 of 5 games"}
    assert theme.SPINNER in home.running_row([one])


async def test_the_template_box_names_where_its_deck_list_is_read(stack: Stack) -> None:
    b = await _member(stack)
    try:
        page = (await b.http.get("/lists/templates")).text
        select = re.search(r"<select id='tpl-deck-sel'[^>]*>", page).group(0)
        source = re.search(r"data-src='([^']+)'", select)
        assert source, select
        r = await b.http.get(source.group(1))
        assert r.status_code == 200 and "42" in [str(d["id"]) for d in r.json()["decks"]], r.text
    finally:
        await b.aclose()


async def test_no_list_form_field_is_named_id_and_hides_the_forms_own_id(stack: Stack) -> None:
    _seed(stack.ark)
    b = await _member(stack)
    try:
        for tab in ("templates", "defaults", "tags", "custom"):
            page = (await b.http.get(f"/lists/{tab}")).text
            assert "<form" in page
            assert not re.findall(r"<(?:input|select|textarea|button)\b[^>]*\bname='id'", page), tab
        r = await _post(b, "custom", action="add_to_deck", custom_id="41", deck="", quantity="1")
        assert not re.findall(r"\bname='id'", r.text)
    finally:
        await b.aclose()


async def test_a_list_read_while_archidekt_is_down_says_when_it_was_read(stack: Stack) -> None:
    b = await _member(stack)
    try:
        first = (await b.http.get("/lists/templates")).text
        assert "Ramp" in first and "notice warn held" not in first
        stack.ark.inject.extend([(503, None)] * 8)
        r = await b.http.get("/lists/templates", headers=RELOAD)
        assert r.status_code == 200 and "Ramp" in r.text, r.text
        note = re.search(r"<p class='notice warn held'[^>]*>(.*?)</p>", r.text, re.S)
        assert note and re.search(r"\d", note.group(1)), r.text
    finally:
        stack.ark.inject.clear()
        await b.aclose()
