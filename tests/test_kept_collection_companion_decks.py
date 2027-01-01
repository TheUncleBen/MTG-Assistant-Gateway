from __future__ import annotations

import asyncio
import dataclasses
import re
from html.parser import HTMLParser

import httpx
import pytest

from mtg_gateway import collection
from mtg_gateway.archidekt import Pacer, page_turn
from mtg_gateway.decks import RateBudget

from .conftest import COLLECTION, Stack, stack_with
from .table_cells import cells
from .test_binder_prices import Clock, _card, _priced_record, _record
from .test_binder_release3 import _big_csv, _copies, _poll
from .test_browse_collection import NAV, linked
from .test_collection_page import _seed
from .test_decks_and_proxy import call, mcp_token, structured

stack_options = stack_with(COLLECTION)

NO_PRICES = dataclasses.replace(COLLECTION, settings={**COLLECTION.settings, "watchlists_enabled": False})
SUB = "user-1"
ARK_LIST = "/api/decks/v3/"
ARK_TREE = "/api/decks/folderTree/"


async def test_the_csv_help_fold_downloads_nothing_so_it_carries_no_icon(stack: Stack) -> None:
    b = await linked(stack)
    try:
        page = (await b.http.get("/collection", headers=NAV)).text
        summary = page.split("<details class='csvhelp'>")[1].split("</summary>")[0]
        assert "column types" in summary
        assert "<svg" not in summary, summary
    finally:
        await b.aclose()


def _rows_by_name(page: str) -> dict[str, str]:
    out = {}
    for row in page.split("<li class='tr row' role='row'")[1:]:
        row = row.split("</li>")[0]
        out[re.search(r"<span class='name' title='([^']+)'>", row).group(1)] = row
    return out


async def test_a_binder_row_with_no_price_stays_blank_and_a_priced_one_shows_it_under_the_name(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    Clock(monkeypatch)
    _priced_record(stack, 1, _card(stack, "Sol Ring", "frc", "21"), 1)
    _record(stack, 3, 9007)
    b = await linked(stack)
    try:
        await b.http.get("/collection")
        await stack.gw.prices.run_daily()
        page = (await b.http.get("/collection?view=list", headers=NAV)).text
        rows = _rows_by_name(page)
        assert cells(rows["Sol Ring"], "prc") == ["$1.28"]
        assert cells(rows["Opt"], "prc") == [""], rows["Opt"]
        under = rows["Sol Ring"].split("<span class='sub'>")[1].split("<span class='s smline'>")[0]
        assert "$1.28" in under, under
        assert "Near Mint" in under and " · " not in under, under
        assert under.count("<span>") >= 4, under
        assert "noprice" not in page.split("id='cards'")[0][-80:]
    finally:
        await b.aclose()


async def test_a_binder_list_with_no_priced_row_hides_the_price_column_and_its_header(stack: Stack) -> None:
    _record(stack, 3, 9007)
    b = await linked(stack)
    try:
        page = (await b.http.get("/collection?view=list", headers=NAV)).text
        assert re.search(r"<ul class='ui-table stk colllist noprice' id='cards'", page)
        assert "ul.colllist.noprice .prc{display:none}" in page
        head = page.split("class='tr th'")[1].split("</li>")[0]
        assert "<span role='columnheader' class='md-hide prc cel'>Price</span>" in head, head
    finally:
        await b.aclose()


@pytest.mark.parametrize(("stack_options", "offered"), [(COLLECTION, True), (NO_PRICES, False)])
async def test_sorting_by_price_is_offered_only_when_prices_are_on(stack: Stack, offered: bool) -> None:
    _record(stack, 3, 9007)
    b = await linked(stack)
    try:
        page = (await b.http.get("/collection", headers=NAV)).text
        assert "<option value='added' selected>" in page
        assert ("<option value='price'>" in page) is offered
        assert ("value='price:desc'" in page) is offered
    finally:
        await b.aclose()


class _NoticeChildren(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.depth = 0
        self.found: list[list[tuple[str, str]]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        cls = dict(attrs).get("class") or ""
        if self.depth == 0:
            if tag == "div" and "notice" in cls.split():
                self.found.append([])
                self.depth = 1
            return
        if self.depth == 1:
            self.found[-1].append((tag, cls))
        if tag not in ("input", "br", "img", "use", "path"):
            self.depth += 1

    def handle_endtag(self, tag: str) -> None:
        if self.depth and tag not in ("input", "br", "img", "use", "path"):
            self.depth -= 1


async def test_a_notice_with_its_own_markup_is_still_one_body_beside_the_close_button(stack: Stack) -> None:
    _seed(stack, 2)
    b = await linked(stack)
    try:
        csrf = await b.csrf("/collection")
        rid, row = next(iter(stack.ark.collections["alice"].items()))
        sel = [f"{rid} {row['card']['oracleCard']['name']}"]
        data = {"csrf": csrf, "action": "bulk", "do": "remove", "sel": sel}
        r = await b.http.post("/collection", data=data)
        page = (await b.http.get(r.headers["location"], headers=NAV)).text
        assert ">Undo</button></form>" in page
        parser = _NoticeChildren()
        parser.feed(page)
        undo = [kids for kids in parser.found if any(tag == "button" for tag, _ in kids)]
        assert [(tag, cls) for tag, cls in undo[0]] == [("button", "nx"), ("div", "nt")], undo
    finally:
        await b.aclose()


async def test_an_assistants_binder_read_never_takes_a_pages_turn_at_archidekt(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = await linked(stack)
    await b.aclose()
    token = await mcp_token(stack.h)
    seen: list[bool] = []
    real = Pacer.enter

    async def recording(self: Pacer, *, first: bool, page: bool, search: bool = False) -> None:
        seen.append(first)
        await real(self, first=first, page=page, search=search)

    monkeypatch.setattr(Pacer, "enter", recording)
    marker = page_turn.set(True)
    try:
        out = structured(await call(stack.h, token, "list_collection", {}))
    finally:
        page_turn.reset(marker)
    assert out["ok"] and seen and not any(seen), seen


@pytest.mark.parametrize(
    "ask",
    [{"add": [{"name": "Notacard Xyzzyplex", "quantity": 1}]}, {"scan_session": "scan_nope"}],
)
async def test_an_unlinked_member_hears_of_the_link_before_anything_else_is_checked(
    stack: Stack, ask: dict
) -> None:
    token = await mcp_token(stack.h)
    seen = len(stack.ark.calls)
    out = structured(await call(stack.h, token, "propose_collection_changes", ask))
    assert out["ok"] is False and out["error"] == "not_linked", out
    assert stack.ark.calls[seen:] == []


async def test_applying_a_proposed_scan_drops_the_saved_scan(stack: Stack) -> None:
    b = await linked(stack)
    try:
        token = await mcp_token(stack.h)
        saved = structured(
            await call(stack.h, token, "save_scan_session", {"name": "Pile", "text": "2 Sol Ring"})
        )
        p = structured(
            await call(stack.h, token, "propose_collection_changes", {"scan_session": saved["id"]})
        )
        assert p["ok"], p
        listed = structured(await call(stack.h, token, "list_scan_sessions"))
        assert [s["name"] for s in listed["sessions"]] == ["Pile"]
        csrf = await b.csrf("/collection")
        r = await b.http.post(
            f"/api/v1/proposals/{p['proposal_id']}/apply",
            headers={"X-CSRF-Token": csrf},
            json={"version": p["version"]},
        )
        assert r.json().get("state") == "applied", r.text
        assert _copies(stack) == 2
        listed = structured(await call(stack.h, token, "list_scan_sessions"))
        assert listed["sessions"] == [], listed
    finally:
        await b.aclose()


async def test_a_member_has_one_import_at_a_time(stack: Stack, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(collection, "IMPORT_PAUSE_POLL", 0.02)
    monkeypatch.setattr(stack.gw.decks, "archidekt_budget", RateBudget(10_000))
    b = await linked(stack)
    try:
        jobs = stack.gw.collection_jobs
        first = jobs.start(SUB, [{"name": "Sol Ring", "quantity": 1}])
        second = jobs.start(SUB, [{"name": "Cultivate", "quantity": 5}])
        assert second["id"] == first["id"], second
        end = await _poll(b, f"/collection/api/import/{first['id']}", ("done", "failed"))
        assert end["state"] == "done" and _copies(stack) == 1, end
    finally:
        await b.aclose()


async def test_an_import_slowed_before_every_card_never_gives_up_while_cards_go_through(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(collection, "IMPORT_PAUSE_POLL", 0.02)
    monkeypatch.setattr(stack.gw.decks, "archidekt_budget", RateBudget(10_000))
    b = await linked(stack)
    orig = stack.ark.transport.handler
    turns = {"writes": 0, "slowed": 0}

    def every_other(req: httpx.Request) -> httpx.Response:
        if req.method in ("POST", "PATCH") and "/api/collection/v2/" in req.url.path:
            turns["writes"] += 1
            if turns["writes"] % 2:
                turns["slowed"] += 1
                return httpx.Response(429, headers={"Retry-After": "0"}, json={"detail": "slow down"})
        return orig(req)

    monkeypatch.setattr(stack.ark.transport, "handler", every_other)
    try:
        csrf = await b.csrf("/collection")
        r = await b.http.post("/collection", data={"csrf": csrf, "action": "import", "text": _big_csv(12)})
        jid = r.headers["location"].split("=", 1)[1]
        end = await _poll(b, f"/collection/api/import/{jid}", ("done", "failed"))
        assert end["state"] == "done" and end["done"] == 12, end
        assert turns["slowed"] == 12 and _copies(stack) == 12
    finally:
        monkeypatch.setattr(stack.ark.transport, "handler", orig)
        await b.aclose()


@pytest.mark.parametrize(
    ("names", "whole"), [(("Sol Ring",), False), (("Sol Ring", "Cultivate", "Island", "Swamp"), True)]
)
async def test_an_import_reads_the_whole_binder_only_when_that_takes_fewer_calls(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, names: tuple[str, ...], whole: bool
) -> None:
    monkeypatch.setattr(collection, "IMPORT_PAUSE_POLL", 0.02)
    monkeypatch.setattr(stack.gw.decks, "archidekt_budget", RateBudget(10_000))
    _seed(stack, 1100)
    b = await linked(stack)
    try:
        csrf = await b.csrf("/collection")
        stack.ark.collection_queries.clear()
        text = "Quantity,Name\n" + "\n".join(f"1,{n}" for n in names)
        r = await b.http.post("/collection", data={"csrf": csrf, "action": "import", "text": text})
        jid = r.headers["location"].split("=", 1)[1]
        end = await _poll(b, f"/collection/api/import/{jid}", ("done", "failed"))
        assert end["state"] == "done", end
        paged = [q for q in stack.ark.collection_queries if "cardName" not in q and q.get("page") != "1"]
        assert bool(paged) is whole, stack.ark.collection_queries
    finally:
        await b.aclose()


@pytest.mark.parametrize("path", ["/decks", "/decks?show=packages"])
async def test_my_decks_is_titled_decks_and_its_three_buttons_say_new_at_every_width(
    stack: Stack, path: str
) -> None:
    b = await linked(stack)
    try:
        page = (await b.http.get(path, headers=NAV)).text
        assert re.findall(r"<h1[^>]*>(.*?)</h1>", page) == ["Decks"]
        acts = page.split("<span class='acts'>")[1].split("<div class='hubbar'>")[0]
        buttons = re.findall(r"<(a|button)\b[^>]*>(.*?)</\1>", acts, re.S)
        labels = [re.sub(r"<svg.*?</svg>|<[^>]+>", "", inner).strip() for _tag, inner in buttons]
        order = ["New package", "New folder", "New deck"]
        assert labels == (order[::-1] if "packages" in path else order), acts
        assert "hide" not in acts, acts
    finally:
        await b.aclose()


async def test_archidekt_failing_on_the_deck_list_is_not_asked_a_second_thing(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = await linked(stack)
    orig = stack.ark.transport.handler
    asked: list[str] = []

    def failing(req: httpx.Request) -> httpx.Response:
        asked.append(req.url.path)
        if req.url.path == ARK_LIST:
            return httpx.Response(403, json={"detail": "no"})
        return orig(req)

    monkeypatch.setattr(stack.ark.transport, "handler", failing)
    try:
        page = (await b.http.get("/decks", headers=NAV)).text
        assert "notice error" in page
        assert ARK_LIST in asked and ARK_TREE not in asked, asked
    finally:
        monkeypatch.setattr(stack.ark.transport, "handler", orig)
        await b.aclose()


async def test_the_deck_list_lets_the_browser_load_its_scryfall_covers(stack: Stack) -> None:
    b = await linked(stack)
    try:
        stack.h.db.save_deck_cover("42", "0" * 8 + "-1111-2222-3333-" + "4" * 12, "Cover", owner_sub=SUB)
        r = await b.http.get("/decks", headers=NAV)
        assert "background-image:url('https://cards.scryfall.io/" in r.text
        rules = dict(
            part.strip().split(" ", 1) for part in r.headers["content-security-policy"].split(";") if part
        )
        assert "https://cards.scryfall.io" in rules["img-src"].split(), rules
    finally:
        await b.aclose()


async def test_the_deck_list_filled_in_later_is_the_one_the_page_draws_tick_boxes_and_all(
    stack: Stack,
) -> None:
    b = await linked(stack)
    try:
        tick = r"<input type='checkbox' name='deck_id'[^>]*>"
        page = (await b.http.get("/decks", headers=NAV)).text
        filled = (await b.http.get("/api/decks/mine?shape=list")).json()["html"]
        assert re.findall(tick, page)
        assert re.findall(tick, filled) == re.findall(tick, page)
    finally:
        await b.aclose()


async def test_opening_a_deck_by_its_number_is_not_read_as_a_deck_called_open(stack: Stack) -> None:
    b = await linked(stack)
    try:
        r = await b.http.get("/decks/open?ref=42", headers=NAV)
        assert r.status_code == 303 and r.headers["location"] == "/decks/42", r.text[:500]
    finally:
        await b.aclose()


@pytest.mark.parametrize("key", ["ok", "err"])
async def test_a_crafted_link_cannot_put_its_own_words_in_a_deck_pages_notice(stack: Stack, key: str) -> None:
    b = await linked(stack)
    try:
        r = await b.http.get("/decks/42", params={key: "Sign in again at elsewhere.example"}, headers=NAV)
        assert r.status_code == 200 and "Sample Commander Deck" in r.text
        assert "elsewhere.example" not in r.text.split("<main", 1)[1]
    finally:
        await b.aclose()


async def test_the_owned_dot_is_only_on_cards_archidekt_marks_as_owned(stack: Stack) -> None:
    _record(stack, 3, 9003)
    b = await linked(stack)
    try:
        page = (await b.http.get("/decks/42", headers=NAV)).text
        rows = re.findall(r"<li class='row[^>]*data-name=.*?</li>", page, re.S)
        dotted = [r for r in rows if "class='owned'" in r]
        assert len(rows) > 3 and len(dotted) == 1 and "Sol Ring" in dotted[0], (len(rows), dotted)
    finally:
        await b.aclose()


async def test_the_deck_page_never_waits_for_the_folder_list(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = await linked(stack)
    orig = stack.ark.transport.handler
    gate = asyncio.Event()
    held: list[str] = []

    async def later(req: httpx.Request) -> httpx.Response:
        await gate.wait()
        return orig(req)

    def slow_tree(req: httpx.Request) -> object:
        if req.url.path == ARK_TREE:
            held.append(req.url.path)
            return later(req)
        return orig(req)

    monkeypatch.setattr(stack.gw.decks, "deck_list_wait", 30.0)
    monkeypatch.setattr(stack.ark.transport, "handler", slow_tree)
    try:
        r = await asyncio.wait_for(b.http.get("/decks/42", headers=NAV), 5.0)
        assert r.status_code == 200 and "Sample Commander Deck" in r.text
        assert held and not gate.is_set()
    finally:
        gate.set()
        monkeypatch.setattr(stack.ark.transport, "handler", orig)
        await b.aclose()
