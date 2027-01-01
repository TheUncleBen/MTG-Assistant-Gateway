from __future__ import annotations

import asyncio
import gc
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from cryptography.fernet import Fernet

from mtg_gateway import binder_library, board, card_models, cards, chatgpt_plugin, prefs
from mtg_gateway.binder_prices import BinderStore
from mtg_gateway.card_models import KeptModels
from mtg_gateway.cards import CardLinks
from mtg_gateway.cardsearch import RulingsCache, TextCache, card_links
from mtg_gateway.db import Database
from mtg_gateway.scan.service import ScanError

from .conftest import Stack
from .input_room import INPUT_ROOM
from .test_card_models import FakeModelsDb
from .test_cards import _printings_link
from .test_cardsearch_browser import _chromium, _page
from .test_companion import NAV, linked_browser
from .test_one_binder import _binder, _owned, _watch_row
from .test_settings_page_browser import _admin
from .test_suggest_browser import Server
from .test_text_zoom_browser import TEXT_200
from .test_track_a_board_db import _db, _proposal, _state
from .test_watchlist import _browser, _post, stack_options  # noqa: F401
from .waits import open_page, settled

SUB = "user-1"


async def test_the_binder_page_brings_the_styles_of_its_card_viewer(stack: Stack) -> None:
    b = await _browser(stack)
    try:
        _binder(stack, [_owned(1, "s1", "Opt")])
        page = (await b.http.get("/binder")).text
        css = "".join(re.findall(r"<style>(.*?)</style>", page, re.S))
        for href in re.findall(r"<link rel='stylesheet' href='([^']+)'", page):
            css += (await b.http.get(href)).text
        assert "/static/cardview.js" in page
        assert re.search(r"\.cardview\{position:fixed", css)
    finally:
        await b.aclose()


@pytest.mark.parametrize("query", ["ok=list&n=2", "ok=list&n=2&m=gone", "ok=alerts", "ok=alerts&n=lots"])
async def test_a_binder_notice_whose_words_are_gone_is_left_out_not_shown_half(
    stack: Stack, query: str
) -> None:
    b = await _browser(stack)
    try:
        whole = await b.http.get("/binder?ok=alerts&n=2")
        page = await b.http.get(f"/binder?{query}")
        notice = "class='notice ok'"
        assert notice in whole.text
        assert page.status_code == 200 and notice not in page.text
    finally:
        await b.aclose()


async def test_all_six_defaults_of_the_form_are_saved_and_one_it_does_not_send_stays(stack: Stack) -> None:
    b = await _browser(stack)
    try:
        r = await _post(b, "/binder/settings", {"alert_drop": "5", "alert_above": "9", "alert_below": "1"})
        assert r.status_code == 303 and "ok=settings" in r.headers["location"]
        now = prefs.alert_defaults(stack.gw.db, SUB)
        assert now == {"drop": 5.0, "above": 9.0, "below": 1.0, "floor": 0.5}
    finally:
        await b.aclose()


async def test_a_caller_who_changes_the_rows_it_got_does_not_change_the_kept_ones(stack: Stack) -> None:
    b = await _browser(stack)
    try:
        _binder(stack, [_owned(1, "s1", "Opt")])
        binder_library.forget()
        svc = stack.gw.prices
        for _ in range(2):
            got = binder_library.all_rows(svc, SUB)
            assert [r["name"] for r in got] == ["Opt"]
            got.clear()
        assert [r["name"] for r in binder_library.all_rows(svc, SUB)] == ["Opt"]
    finally:
        await b.aclose()


async def test_a_newly_saved_default_floor_reaches_the_rows_already_worked_out(stack: Stack) -> None:
    b = await _browser(stack)
    try:
        with stack.gw.db.tx() as c:
            _watch_row(c, "w1", "s1", drop=10.0)
        binder_library.forget()
        svc = stack.gw.prices
        assert binder_library.all_rows(svc, SUB)[0]["under"] == 9.0
        r = await _post(b, "/binder/settings", {"alert_drop": "10", "alert_floor": "4"})
        assert r.status_code == 303 and "ok=settings" in r.headers["location"]
        assert binder_library.all_rows(svc, SUB)[0]["under"] == 6.0
    finally:
        await b.aclose()


def test_what_a_write_answer_leaves_out_stays_as_last_read(tmp_path: Path) -> None:
    db = Database(tmp_path / "b.sqlite")
    db.upsert_user("m1", email=None, name=None, preferred_username="m1", groups=[])
    store = BinderStore(db)
    read = {"id": 7, "name": "Opt", "scryfall_id": "s1", "set_name": "Made Up", "quantity": 1}
    store.replace("m1", [read], complete=True)
    store.put("m1", {"id": 7, "name": "", "scryfall_id": "", "set_name": None, "quantity": 3})
    (row,) = store.listing("m1")["rows"]
    db.close()
    assert {k: row[k] for k in read} == {**read, "quantity": 3}


def test_lifting_a_dependency_hold_keeps_the_hold_for_a_replacement_applied_alone(tmp_path: Path) -> None:
    db = _db(tmp_path)
    try:
        for pid in ("base", "top"):
            assert _proposal(db, pid)
        assert db.link_proposals("top", "m1", "depends_on", "base")
        assert db.set_hold("top", "m1", "depends:base:rejected|replaces:old:applied")
        board.settle(SimpleNamespace(db=db), "m1", "base", "pending")
        top = db.get_proposal("top", "m1")
        assert (top["status"], top["status_reason"]) == ("held", "replaces:old:applied")
    finally:
        db.close()


def test_a_note_already_held_is_also_told_its_replaced_note_was_applied(tmp_path: Path) -> None:
    db = _db(tmp_path)
    try:
        for pid in ("old", "new"):
            assert _proposal(db, pid)
        assert db.link_proposals("new", "m1", "replaces", "old")
        assert db.set_hold("new", "m1", "depends:base:rejected")
        _state(db, "old", "applied")
        board.hold_replacing(SimpleNamespace(db=db), "m1", "old")
        assert db.get_proposal("new", "m1")["status_reason"] == "depends:base:rejected|replaces:old:applied"
    finally:
        db.close()


def test_starting_points_on_a_phone_line_up_as_one_list_however_long_their_labels(tmp_path: Path) -> None:
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    server = Server(tmp_path)
    server.start()
    try:
        sid = server.sign_in()
        exe = _chromium()
        with sync_playwright() as p:
            browser, page, _errors = _page(p, server, sid, 360, "light", exe)
            open_page(page, f"{server.base}/search")
            boxes = page.evaluate(
                "() => [...document.querySelectorAll('.popular .rows > a')].map(a => {"
                " const r = a.getBoundingClientRect(); return [Math.round(r.x), Math.round(r.width)]; })"
            )
            browser.close()
        assert len(boxes) > 5 and len({tuple(b) for b in boxes}) == 1, boxes
    finally:
        server.stop()


def test_my_models_lists_only_the_members_own_whatever_the_store_answers(monkeypatch: Any) -> None:
    monkeypatch.setattr(card_models, "SWITCHED_ON", True)
    rows = [
        {"name": "Opt", "card_key": "opt", "added_by": "alice"},
        {"name": "Ponder", "card_key": "ponder", "added_by": "bob"},
    ]
    store = SimpleNamespace(
        card_models_of=lambda _sub: rows,
        get_card_models=lambda *_: [],
        put_card_model=lambda *_: True,
        delete_card_model=lambda *_: True,
        count_card_models=lambda _sub: 0,
    )
    assert [m["name"] for m in KeptModels(store).mine("alice")] == ["Opt"]


def test_a_saved_model_that_cannot_be_checked_is_not_saved_over(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(card_models, "SWITCHED_ON", True)
    db = FakeModelsDb(tmp_path / "t.sqlite")

    def unreadable(keys: list[str], sub: str) -> list[dict[str, Any]]:
        raise OSError("disk")

    monkeypatch.setattr(db, "get_card_models", unreadable)
    out = KeptModels(db).keep("alice", [{"name": "Opt", "inert": True}], ["Opt"], unmodeled=["Opt"])
    assert out["kept"] == [] and "could not check" in out["refused"][0]["why"]
    assert db.rows == {}
    db.close()


@pytest.mark.parametrize(
    "front,back,kept",
    [(141, 0, True), (142, 0, False), (141, 141, True), (100, 100, True), (10, 280, False)],
)
def test_each_face_may_be_141_long_and_a_two_faced_name_twice_that(
    tmp_path: Path, monkeypatch: Any, front: int, back: int, kept: bool
) -> None:
    monkeypatch.setattr(card_models, "SWITCHED_ON", True)
    db = FakeModelsDb(tmp_path / "t.sqlite")
    name = "A" * front + (" // " + "B" * back if back else "")
    out = KeptModels(db).keep("alice", [{"name": name[:141], "inert": True}], [name], unmodeled=[name])
    assert [bool(out["kept"]), bool(out["refused"])] == [kept, not kept], out
    db.close()


def test_the_saved_data_fold_looks_like_every_other_show_more(tmp_path: Path, monkeypatch: Any) -> None:
    _models_page(tmp_path, monkeypatch, 390, _check_fold)


def test_the_search_hint_is_not_cut_in_a_narrow_box_at_double_text(tmp_path: Path, monkeypatch: Any) -> None:
    _models_page(tmp_path, monkeypatch, 390, _check_hint)


def _check_fold(page: Any) -> None:
    look = (
        "s => { const c = getComputedStyle(s); return [c.borderTopStyle, c.borderTopWidth,"
        " c.borderTopLeftRadius, c.paddingLeft, c.fontSize, c.color, c.backgroundColor, c.display]; }"
    )
    page.evaluate(
        "() => document.querySelector('.mm-body').insertAdjacentHTML('beforeend',"
        " \"<details><summary class='fold-btn' id='other'>Show more</summary></details>\")"
    )
    page.evaluate("() => document.querySelectorAll('.mm-item details').forEach(d => d.open = false)")
    page.evaluate("() => document.querySelector('.mm-item details').open = true")
    saved = page.locator(".mm-item .mm-raw > summary").first.evaluate(look)
    assert saved == page.locator("#other").evaluate(look), saved


def _check_hint(page: Any) -> None:
    page.evaluate(TEXT_200)
    page.locator(".mm-search").evaluate("el => { el.style.cssText = 'flex:none;min-width:0;width:240px'; }")
    settled(page)
    wide, room = page.locator("#mm-q").evaluate(
        "el => { const c = getComputedStyle(el), x = document.createElement('canvas').getContext('2d');"
        " x.font = [c.fontStyle, c.fontWeight, c.fontSize, c.fontFamily].join(' ');"
        " return [x.measureText(el.placeholder).width," + INPUT_ROOM + "(el)]; }"
    )
    assert 0 < wide <= room, (wide, room)


def _models_page(tmp_path: Path, monkeypatch: Any, width: int, check: Any) -> None:
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    monkeypatch.setattr(card_models, "SWITCHED_ON", True)
    server = Server(tmp_path, admin_group="mtg-admins")
    server.start()
    try:
        sid = _admin(server)
        for i, name in enumerate(["Opt", "Ponder", "Swamp", "Sol Ring", "Island", "Forest", "Plains"]):
            server.db.put_card_model(name.casefold(), name, '{"name": "x", "inert": true}', SUB, 100 + i)
        exe = _chromium()
        with sync_playwright() as p:
            browser, page, _errors = _page(p, server, sid, width, "light", exe)
            open_page(page, f"{server.base}/history/models")
            check(page)
            browser.close()
    finally:
        server.stop()


async def test_without_scripts_the_remove_confirm_is_drawn_open(stack: Stack, monkeypatch: Any) -> None:
    monkeypatch.setattr(card_models, "SWITCHED_ON", True)
    b = await linked_browser(stack)
    try:
        gw = stack.h.app.state.gateway
        gw.db.put_card_model("opt", "Opt", '{"name": "x", "inert": true}', SUB, 100)
        page = (await b.http.get("/history/models?remove=Opt", headers=NAV)).text
        tag = re.search(r"<div[^>]*id='rm-mine-opt'[^>]*>", page)
        assert tag and " data-open" in tag.group(0) and " hidden" not in tag.group(0), tag
    finally:
        await b.aclose()


def _links() -> CardLinks:
    return CardLinks(Fernet.generate_key().decode(), "https://mtg.test")


def _token(links: CardLinks, sub: str, ref: str) -> str:
    return links.issue(sub, "printings", ref).rsplit("/", 1)[1]


def _clock(monkeypatch: Any) -> list[float]:
    clock = [1_800_000_000.0]
    monkeypatch.setattr(cards.time, "time", lambda: clock[0])
    return clock


def test_a_link_with_a_kept_answer_but_no_counter_is_used_up(monkeypatch: Any) -> None:
    _clock(monkeypatch)
    links = _links()
    token = _token(links, "alice", "42")
    links.remember(token, {"ok": True})
    assert not links.use(token, "alice")


def test_a_links_counter_lives_from_the_links_issue_not_from_its_first_use(monkeypatch: Any) -> None:
    clock = _clock(monkeypatch)
    monkeypatch.setattr(cards, "LINK_USES_SIZE", 2)
    links = _links()
    old = _token(links, "alice", "1")
    clock[0] += links.ttl - 10
    assert links.use(old, "alice")
    clock[0] += 11
    for ref in ("2", "3"):
        assert links.use(_token(links, "alice", ref), "alice")
    assert old not in links._uses and len(links._uses) == 2
    assert "alice" not in links._dropped_upto


def test_a_refused_fetch_does_not_move_a_spent_counter_to_the_back_of_the_queue(monkeypatch: Any) -> None:
    clock = _clock(monkeypatch)
    monkeypatch.setattr(cards, "LINK_USES_SIZE", 2)
    links = _links()
    spent, other = _token(links, "alice", "1"), _token(links, "alice", "2")
    for _ in range(cards.LINK_MAX_USES):
        assert links.use(spent, "alice")
    clock[0] += 1
    assert links.use(other, "alice")
    assert not links.use(spent, "alice")
    assert links.use(_token(links, "alice", "3"), "alice")
    assert links.use(other, "alice")


def test_the_mark_for_a_dropped_counter_is_kept_until_its_link_expires(monkeypatch: Any) -> None:
    clock = _clock(monkeypatch)
    monkeypatch.setattr(cards, "LINK_USES_SIZE", 2)
    links = _links()
    spent = _token(links, "alice", "1")
    for _ in range(cards.LINK_MAX_USES):
        assert links.use(spent, "alice")
    clock[0] += 5
    for who in ("bob", "carol"):
        assert links.use(_token(links, who, "2"), who)
    assert spent not in links._uses
    clock[0] += links.ttl - 5
    assert links.use(_token(links, "dan", "3"), "dan")
    assert links.open(spent) is not None
    assert not links.use(spent, "alice")


async def test_printings_from_the_local_copy_are_asked_again_once_scryfall_answers(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = stack.h
    link, _ = await _printings_link(h)
    path = link[len("https://mtg.test") :]
    answers = iter([{"cards": [], "from_local_copy": True}, {"cards": [], "fresh": True}])

    async def fake(oracle_id: str, **_: Any) -> dict[str, Any]:
        return next(answers)

    monkeypatch.setattr(h.app.state.gateway.scan, "printings", fake)
    first = await h.http.get(path)
    assert first.json()["from_local_copy"] is True and "no-store" in first.headers["cache-control"]
    assert (await h.http.get(path)).json().get("fresh") is True


@pytest.mark.parametrize(
    "form,url,asks", [(None, None, True), (object(), None, True), (None, object(), False)]
)
def test_an_older_client_that_declares_elicitation_alone_gets_forms(form: Any, url: Any, asks: bool) -> None:
    caps = SimpleNamespace(elicitation=SimpleNamespace(form=form, url=url), extensions={})
    assert cards.client_elicits_forms(SimpleNamespace(client_capabilities=caps)) is asks


def test_a_card_link_with_a_backslash_a_browser_would_read_as_a_slash_is_dropped() -> None:
    assert card_links({"related_uris": {"edhrec": "https://edhrec.com/cards\\..\\elsewhere"}}) == {}


def test_the_card_text_read_longest_ago_is_the_one_dropped() -> None:
    cache = TextCache(max_items=2)
    cache.put("Opt", {"n": 1})
    cache.put("Ponder", {"n": 2})
    assert cache.get("Opt") == {"n": 1}
    cache.put("Swamp", {"n": 3})
    assert cache.get("Opt") == {"n": 1} and cache.get("Ponder") is None


def test_the_rulings_read_longest_ago_are_the_ones_dropped() -> None:
    cache = RulingsCache(max_items=2)
    cache.put("a", [])
    cache.put("b", [])
    assert cache.get("a") == []
    cache.put("c", [])
    assert cache.get("a") == [] and cache.get("b") is None


async def test_a_waiter_leaving_does_not_cancel_the_fetch_it_shared() -> None:
    cache = TextCache()
    release = asyncio.Event()
    calls: list[str] = []

    async def source(name: str) -> dict[str, Any]:
        calls.append(name)
        await release.wait()
        return {"name": "Opt"}

    first = asyncio.create_task(cache.fetch("Opt", source))
    await asyncio.sleep(0)
    leaving = asyncio.create_task(cache.fetch("Opt", source))
    await asyncio.sleep(0.01)
    leaving.cancel()
    await asyncio.sleep(0.01)
    release.set()
    got = await asyncio.gather(first, leaving, return_exceptions=True)
    assert isinstance(got[1], asyncio.CancelledError)
    assert not isinstance(got[0], BaseException), got[0]
    assert got[0]["name"] == "Opt" and calls == ["Opt"]


async def test_an_unknown_name_asked_again_costs_no_second_request() -> None:
    cache = TextCache()
    calls: list[str] = []

    async def unknown(name: str) -> dict[str, Any]:
        calls.append(name)
        raise ScanError("not_found", "no card of that name")

    for _ in range(3):
        with pytest.raises(ScanError) as err:
            await cache.fetch("Nothing Here", unknown)
        assert err.value.kind == "not_found"
    assert calls == ["Nothing Here"]


async def test_a_failed_fetch_nobody_else_waits_for_logs_no_asyncio_warning() -> None:
    loop = asyncio.get_running_loop()
    seen: list[dict[str, Any]] = []
    was = loop.get_exception_handler()
    loop.set_exception_handler(lambda _loop, context: seen.append(context))

    async def down(name: str) -> dict[str, Any]:
        raise ScanError("unavailable", "down")

    try:
        try:
            await TextCache().fetch("Opt", down)
        except ScanError:
            pass
        gc.collect()
        await asyncio.sleep(0)
    finally:
        loop.set_exception_handler(was)
    assert seen == []


def test_an_author_name_over_openais_120_characters_is_cut_so_the_file_uploads() -> None:
    base = chatgpt_plugin.plugin_dir()
    assert base is not None
    site = "Cards " * 40
    doc = chatgpt_plugin.manifest(base, site.strip(), "https://mtg.test")
    assert 0 < len(doc["author"]["name"]) <= 120
