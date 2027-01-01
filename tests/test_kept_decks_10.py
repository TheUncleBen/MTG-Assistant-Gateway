from __future__ import annotations

import asyncio
import contextlib
import sqlite3
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from mtg_gateway import dbwait
from mtg_gateway import decks as decks_mod
from mtg_gateway.db import Database
from mtg_gateway.decks import DeckService, ShortReads

from .conftest import Stack, make_settings
from .test_approval_modes import _adds, _set_mode
from .test_archidekt_turns import _Gated, _read, _service
from .test_background_apply import THREE, _hold, _until
from .test_deck_add_browser import _open, _skip_without_chromium
from .test_deck_custom_cards import _propose as _propose_custom
from .test_deck_custom_cards import _seed
from .test_decks_and_proxy import Browser, call, linked_user, structured
from .test_editor_browser import _link
from .test_folder_move_delete import _browser, _setup, _spy
from .test_interrupted_apply import ONE, _crash, _end, _hang, _start_apply
from .test_interrupted_apply import _propose as _propose_one
from .test_scan_browser import _chromium_path
from .test_speed import _linked
from .test_suggest_browser import Server
from .waits import open_page


class _Clock:
    def __init__(self) -> None:
        self.ahead = 0.0

    def monotonic(self) -> float:
        return time.monotonic() + self.ahead

    def __getattr__(self, name: str) -> object:
        return getattr(time, name)


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> _Clock:
    fake = _Clock()
    monkeypatch.setattr(decks_mod, "time", fake)
    return fake


def _skip_ahead(monkeypatch: pytest.MonkeyPatch, seconds: float) -> None:
    loop = asyncio.get_running_loop()
    real = loop.time
    monkeypatch.setattr(loop, "time", lambda: real() + seconds)


async def test_an_apply_call_answers_applying_within_45_seconds(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    p = structured(await call(h, token, "propose_deck_changes", {"deck_id": "42", "changes": THREE}))
    release = _hold(ark, lambda r: r.method == "PATCH" and len(ark.patches) >= 1)
    args = {"proposal_id": p["proposal_id"]}
    task = asyncio.create_task(call(h, token, "apply_proposal", args))
    try:
        await _until(lambda: len(ark.patches) >= 1)
        _skip_ahead(monkeypatch, 45)
        done, _ = await asyncio.wait({task}, timeout=2)
        assert done, "the call was still waiting"
        assert structured(task.result())["state"] == "applying"
    finally:
        release.set()
        await task
        await _until(lambda: not h.app.state.gateway.decks._running)


async def test_an_apply_that_crashed_after_a_write_began_never_says_nothing_changed(
    stack: Stack,
) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    await _set_mode(h, "auto")
    pid = await _propose_one(h, token, ONE)
    out, release = _hang(ark, method="PATCH", path="/decks/42/modifyCards")
    task = await _start_apply(stack, token, pid, out)
    gone = _crash(stack)
    try:
        assert h.db.fail_interrupted_applies() == 1
        got = structured(await call(h, token, "get_proposal", {"proposal_id": pid}))
        assert got["state"] == "failed" and got["may_have_changed"], got
        assert "Nothing was changed" not in got["next_step"], got["next_step"]
    finally:
        await _end(stack, task, release, gone)


async def test_recording_an_applys_outcome_waits_out_a_write_lock_for_five_minutes(
    stack: Stack, clock: _Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = stack.h
    token = await linked_user(stack)
    await _set_mode(h, "auto")
    pid = await _propose_one(h, token, ONE)
    real = h.db.finish_proposal

    def locked_for_a_while(*args: object, **kwargs: object) -> None:
        if kwargs.get("state") != "applying" and clock.ahead < 300:
            clock.ahead += 30
            raise sqlite3.OperationalError("database is locked")
        real(*args, **kwargs)

    monkeypatch.setattr(h.db, "finish_proposal", locked_for_a_while)
    await call(h, token, "apply_proposal", {"proposal_id": pid})
    await _until(lambda: not h.app.state.gateway.decks._running)
    assert clock.ahead == 300
    assert h.db.get_proposal(pid, "user-1")["state"] == "applied"


async def test_a_delete_pressed_ten_minutes_after_its_box_reads_the_deck_again(
    stack: Stack, clock: _Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    await linked_user(stack)
    _setup(stack)
    b, csrf = await _browser(stack)
    calls = _spy(stack, monkeypatch)
    try:
        await b.http.get("/decks/api/decks/201/delete-info")
        clock.ahead = 600
        opened = len(calls)
        r = await b.http.post(
            "/decks/api/decks/201/delete",
            json={"typed_name": "Precon deck"},
            headers={"X-CSRF-Token": csrf},
        )
        assert r.status_code == 200, r.text
    finally:
        await b.aclose()
    assert calls[opened] == ("GET", "/decks/201/"), calls[opened:]


async def test_one_members_twelve_reads_never_put_more_than_five_on_archidekt_at_once(
    tmp_path: Path,
) -> None:
    gated = _Gated()
    svc = _service(tmp_path, gated)
    reads = [_read(svc, str(n)) for n in range(1, 13)]
    try:
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(0.5):
                while len(gated.started) <= 5:
                    await asyncio.sleep(0.005)
        assert 1 <= len(gated.started) <= 5
    finally:
        gated.release.set()
        await asyncio.gather(*reads, return_exceptions=True)


async def test_a_cold_deck_list_never_holds_the_page_for_five_seconds(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = await _linked(stack, "/decks")
    svc = stack.h.app.state.gateway.decks
    real = svc.client.list_decks
    asked, release = asyncio.Event(), asyncio.Event()

    async def held(*args: object, **kwargs: object) -> object:
        asked.set()
        await release.wait()
        return await real(*args, **kwargs)

    monkeypatch.setattr(svc.client, "list_decks", held)
    task = asyncio.create_task(b.http.get("/decks?view=list", headers={"accept": "text/html"}))
    try:
        await asyncio.wait_for(asked.wait(), 5)
        _skip_ahead(monkeypatch, 5)
        done, _ = await asyncio.wait({task}, timeout=2)
        assert done, "the page was still waiting"
        assert "data-decks-src=" in task.result().text
    finally:
        release.set()
        await task
        await b.aclose()


async def test_a_custom_cards_change_offers_no_undo_as_snapshots_do_not_cover_it(
    stack: Stack,
) -> None:
    h, ark = stack.h, stack.ark
    _seed(ark)
    token = await linked_user(stack)
    await _set_mode(h, "semi")
    b = Browser(h)
    await b.login()

    async def apply(p: dict) -> None:
        args = {"proposal_id": p["proposal_id"]}
        out = structured(await call(h, token, "apply_proposal", args))
        assert out["state"] == "applied", out

    async def listed() -> str:
        return (await b.http.get("/proposals", headers={"accept": "text/html"})).text

    try:
        await apply(await _propose_custom(h, token, [{"action": "add", "custom_card_id": 41}]))
        assert "action='/proposals/undo'" not in await listed()
        await apply(structured(await _adds(h, token, 1)))
        assert "action='/proposals/undo'" in await listed()
    finally:
        await b.aclose()


def test_a_used_up_budget_of_ten_calls_per_ten_minutes_gives_back_one_a_minute(
    tmp_path: Path, clock: _Clock
) -> None:
    settings = make_settings(tmp_path, archidekt_calls_per_10_min=10)
    db = Database(tmp_path / "budget.sqlite")
    svc = DeckService(settings, db, SimpleNamespace(pacer=None))
    try:
        assert [svc.budget_refusal("m1") for _ in range(10)] == [None] * 10
        assert "last 10 minutes" in str(svc.budget_refusal("m1"))
        clock.ahead = 61
        assert svc.budget_refusal("m1") is None
        assert svc.budget_refusal("m1") is not None
    finally:
        db.close()


async def test_a_read_under_way_keeps_nothing_when_a_crowd_of_writes_forgets_the_counters() -> None:
    reads = ShortReads(60)
    asked, release = asyncio.Event(), asyncio.Event()

    async def before_the_write() -> str:
        asked.set()
        await release.wait()
        return "old"

    async def after_the_write() -> str:
        return "new"

    under_way = asyncio.create_task(reads.get("m1", ("deck",), before_the_write))
    await asked.wait()
    reads.drop("m1")
    for n in range(10_000):
        reads.drop(f"other-{n}")
    release.set()
    assert await under_way == "old"
    assert await reads.get("m1", ("deck",), after_the_write) == "new"


async def test_a_name_that_cannot_be_judged_is_not_refused(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = stack.h
    token = await linked_user(stack)

    async def unjudged(names: list[str]) -> dict[str, bool | None]:
        return {n: None for n in names}

    monkeypatch.setattr(h.app.state.gateway.decks, "known_cards", unjudged)
    changes = [{"action": "add", "card_name": "Arcane Signet"}]
    args = {"deck_id": "42", "changes": changes}
    p = structured(await call(h, token, "propose_deck_changes", args))
    assert p["ok"] and p["state"] == "pending", p


async def test_a_long_list_costs_archidekt_no_more_lookups_than_a_short_one(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)

    async def real(names: list[str]) -> dict[str, bool | None]:
        return {n: True for n in names}

    monkeypatch.setattr(h.app.state.gateway.decks, "known_cards", real)
    seen: list[str] = []
    orig = ark.transport.handler

    def counting(req: httpx.Request) -> httpx.Response:
        if "/cards/" in req.url.path:
            seen.append(str(req.url))
        return orig(req)

    monkeypatch.setattr(ark.transport, "handler", counting)
    counts = []
    for size, word in ((12, "Short"), (30, "Long")):
        seen.clear()
        changes = [{"action": "add", "card_name": f"{word} Kraken {n}"} for n in range(size)]
        args = {"deck_id": "42", "changes": changes}
        p = structured(await call(h, token, "propose_deck_changes", args))
        assert p["ok"], p
        counts.append(len(seen))
    assert 0 < counts[0] == counts[1] <= 20, counts


@pytest.fixture
def web(tmp_path: Path):
    s = Server(tmp_path)
    s.sf.catalog = s.sf.names_catalog()
    s.app.state.gateway.scan.names.set_names(s.sf.catalog)
    s.start()
    try:
        yield s
    finally:
        s.stop()


@pytest.fixture
def _chromium() -> str:
    pytest.importorskip("playwright")
    path = _chromium_path()
    if path == "missing":
        pytest.skip("no Chromium available for Playwright")
    return path


def test_the_busy_pages_button_keeps_a_44_px_touch_size(_chromium: str) -> None:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=_chromium, args=["--no-sandbox"])
        page = browser.new_page()
        page.set_content(dbwait.busy_page("/account", "POST", None))
        box = page.locator("button").bounding_box()
        browser.close()
    assert box["height"] >= 44 and box["width"] >= 44, box


def test_a_print_picker_opened_from_the_add_box_sits_above_it_and_its_scrim(
    web: Server, _chromium: str
) -> None:
    from playwright.sync_api import sync_playwright

    _skip_without_chromium()
    sid = _link(web)
    with sync_playwright() as p:
        browser, page, errors, _edits = _open(p, web, sid, 1366)
        open_page(page, f"{web.base}/decks/42")
        box = page.locator("#quick")
        box.click()
        box.press_sequentially("swam", delay=30)
        page.locator("[role=option]").first.wait_for(timeout=3000)
        box.press("Enter")
        printing = page.locator(".mtgbox.addbox-preview #ap-print:not([disabled])")
        printing.click(timeout=5000)
        page.locator(".printpick.open[role=dialog]").wait_for(timeout=3000)
        top = page.evaluate(
            """() => [[0.5, 0.5], [0.02, 0.02], [0.98, 0.98]].map(([x, y]) =>
                 !!document.elementFromPoint(innerWidth * x, innerHeight * y).closest('.printpick'))"""
        )
        assert top == [True, True, True]
        assert errors == []
        browser.close()
