from __future__ import annotations

import asyncio
import dataclasses
import gc
import io
import json
import re
import time
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
import pytest

from mtg_gateway import archidekt, plugin_page, prefs, profile_page, sync
from mtg_gateway.decks import current_client

from .conftest import FakeIdP, Harness, Stack, StackOptions, open_stack, stack_with
from .test_app_signin import client, go_on, pair
from .test_approval_modes import SHIPPED
from .test_decks_and_proxy import Browser, call, linked_user, structured

SUB = "user-1"
NAV = {"Accept": "text/html"}
CHANGE = [{"action": "set_quantity", "card_name": "Forest", "quantity": 3}]

stack_options = stack_with(
    StackOptions(
        settings={**SHIPPED.settings, "watchlists_enabled": True, "deck_sync_minutes": 30},
        scryfall=True,
    )
)


async def _linked(stack: Stack) -> Browser:
    b = Browser(stack.h)
    await b.login()
    r = await b.link("alice", "pw-alice")
    assert r.status_code == 303, r.text
    return b


async def _proposed(stack: Stack, tool: str = "propose_deck_changes", **args: Any) -> str:
    token = await linked_user(stack)
    args = args or {"deck_id": "42", "changes": CHANGE}
    out = structured(await call(stack.h, token, tool, args))
    assert out["ok"], out
    return out["proposal_id"]


async def _review(stack: Stack, path: str) -> str:
    b = Browser(stack.h)
    try:
        await b.login()
        r = await b.http.get(path, headers=NAV)
        assert r.status_code == 200, r.text
        return r.text
    finally:
        await b.aclose()


def _audit(stack: Stack, event: str) -> dict[str, Any]:
    rows = [r for r in stack.h.db.audit_recent(200) if r["event"] == event]
    assert rows, event
    return rows[0]


def _save(stack: Stack, pid: str, **extra: Any) -> None:
    stack.h.db.save_proposal(
        {
            "id": pid,
            "owner_sub": SUB,
            "kind": "edit",
            "deck_id": "42",
            "deck_name": "Liesa Test Deck",
            "baseline_fingerprint": "f",
            "changes": [],
            "diff_text": "+1 Sol Ring",
            "expires_at": int(time.time()) + 3600,
            "created_by_client": "__browser__",
            **extra,
        }
    )


def _set(stack: Stack, sql: str, *args: Any) -> None:
    with stack.h.db.tx() as c:
        c.execute(sql, args)


async def test_what_the_account_form_does_is_recorded_as_the_members_own_browser(stack: Stack) -> None:
    b = await _linked(stack)
    try:
        csrf = await b.csrf()
        token = current_client.set(None)
        try:
            r = await b.http.post("/account", data={"csrf": csrf, "action": "unlink"})
        finally:
            current_client.reset(token)
        assert r.status_code == 303, r.text
    finally:
        await b.aclose()
    assert _audit(stack, "archidekt_unlinked")["detail"]["origin"] == "browser"


async def test_what_the_assistant_form_does_is_recorded_as_the_browser_never_the_assistant(
    stack: Stack,
) -> None:
    token = await linked_user(stack)
    await call(stack.h, token, "account_status")
    b = Browser(stack.h)
    try:
        await b.login()
        page = (await b.http.get("/account/assistants", headers=NAV)).text
        href = re.search(r"href='(/account/assistants/(?!default)[^'?]+)'", page)
        assert href, page
        r = await b.http.post(
            href.group(1), data={"csrf": await b.csrf(), "action": "mode", "mode": "default"}
        )
        assert r.status_code == 303 and "ok=mode_default" in r.headers["location"], r.text
    finally:
        await b.aclose()
    assert _audit(stack, "assistant_mode_set")["client_id"] == "__browser__"


async def test_a_reject_on_the_review_page_is_recorded_as_the_members_own_browser(stack: Stack) -> None:
    pid = await _proposed(stack)
    b = Browser(stack.h)
    try:
        await b.login()
        form = await b.review_form(f"/proposals/{pid}")
        token = current_client.set(None)
        try:
            r = await b.http.post(f"/proposals/{pid}", data={**form, "action": "reject"})
        finally:
            current_client.reset(token)
        assert r.headers["location"] == f"/proposals/{pid}?ok=rejected", r.headers["location"]
    finally:
        await b.aclose()
    row = _audit(stack, "proposal_rejected")
    assert row["client_id"] == "__browser__" and row["detail"]["origin"] == "browser"


async def test_a_crafted_link_adds_no_words_to_a_failed_changes_error_box(stack: Stack) -> None:
    pid = await _proposed(stack)
    _set(stack, "UPDATE proposals SET state = 'failed', result_json = ? WHERE id = ?", "{}", pid)
    plain = await _review(stack, f"/proposals/{pid}?err=failed")
    words = "why=PLANTED&reason=PLANTED&msg=PLANTED&error=PLANTED"
    crafted = await _review(stack, f"/proposals/{pid}?err=failed&{words}")
    box = r"<div[^>]*class='notice err[^']*'[^>]*>.*?</div>"
    said = re.findall(box, plain, re.S)
    assert said and re.findall(box, crafted, re.S) == said, said


async def test_on_its_own_page_the_title_carries_the_number_the_heading_leaves_to_it(
    stack: Stack,
) -> None:
    pid = await _proposed(stack)
    page = await _review(stack, f"/proposals/{pid}?full=1")
    title = re.search(r"<h1 class='page-only'>(.*?)</h1>", page)
    assert title and "#1 " in title.group(1), title


async def test_a_press_from_a_page_drawn_before_the_status_field_skips_the_held_check(
    stack: Stack,
) -> None:
    pid = await _proposed(stack)
    b = Browser(stack.h)
    try:
        await b.login()
        form = await b.review_form(f"/proposals/{pid}")
        form.pop("seen_status", None)
        form.pop("seen_status_at", None)
        _set(stack, "UPDATE proposals SET status = 'held', status_at = 5 WHERE id = ?", pid)
        r = await b.http.post(f"/proposals/{pid}", data={**form, "action": "apply"})
        assert "err=" not in r.headers["location"], r.headers["location"]
        assert stack.h.db.get_proposal(pid, "user-1")["state"] == "applied"
    finally:
        await b.aclose()


@pytest.mark.parametrize("pressed", [True, False])
async def test_the_return_page_opens_the_app_by_itself_only_after_the_persons_continue(
    tmp_path: Path, idp: FakeIdP, pressed: bool
) -> None:
    async with open_stack(tmp_path, idp) as st:
        h: Harness = st.h
        _v, challenge = pair()
        async with client(h) as browser:
            r = await go_on(browser, {"next": "/", "app_challenge": challenge})
            if not pressed:
                with h.db.tx() as c:
                    (row,) = c.execute("SELECT id, params_json FROM login_sessions").fetchall()
                    params = json.loads(row["params_json"])
                    assert params.pop("app_continued") == "1"
                    c.execute(
                        "UPDATE login_sessions SET params_json = ? WHERE id = ?",
                        (json.dumps(params), row["id"]),
                    )
            cb = urlparse(await h.idp_leg(r))
            to = urlparse((await browser.get(f"{cb.path}?{cb.query}")).headers["location"])
            page = await browser.get(f"{to.path}?{to.query}")
            link = re.search(r"<a [^>]*id='app-return'[^>]*>", page.text)
            assert link, page.text
            assert ("data-auto='1'" in link.group(0)) is pressed


async def test_a_session_ends_once_a_changed_required_group_no_longer_grants_access(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = Browser(stack.h)
    try:
        await b.login()
        assert (await b.http.get("/account/details", headers=NAV)).status_code == 200
        changed = dataclasses.replace(stack.gw.settings, required_group="another-group")
        monkeypatch.setattr(stack.gw, "settings", changed)
        r = await b.http.get("/account/details", headers=NAV)
        assert r.status_code in (302, 303) and "/account/details" in r.headers["location"], r.status_code
    finally:
        await b.aclose()


async def test_the_deck_sync_a_page_load_starts_does_not_take_the_pages_turn_at_archidekt(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = await _linked(stack)
    background: list[bool] = []
    pages: list[bool] = []

    async def check(sub: str) -> None:
        background.append(archidekt.page_turn.get())

    def handle(request: httpx.Request) -> httpx.Response:
        pages.append(archidekt.page_turn.get())
        return stack.ark.handle(request)

    try:
        monkeypatch.setattr(sync, "OPEN_GAP", 0)
        monkeypatch.setattr(stack.gw.sync, "check", check)
        monkeypatch.setattr(
            stack.gw.decks.client, "_http", httpx.AsyncClient(transport=httpx.MockTransport(handle))
        )
        assert (await b.http.get("/decks/42", headers=NAV)).status_code == 200
        await asyncio.sleep(0)
        assert True in pages
        assert background and not any(background), background
    finally:
        await b.aclose()


async def test_the_delete_box_offers_keeping_first_and_the_one_red_button_last(stack: Stack) -> None:
    pid = await _proposed(stack, "propose_delete_deck", deck_id="42")
    page = await _review(stack, f"/proposals/{pid}")
    box = page.split("id='confirm-delete'")[1].split("</div></div>")[0]
    buttons = re.findall(r"<button [^>]*>", box)
    buttons = [x for x in buttons if "data-cancel" in x or "value='apply'" in x]
    assert len(buttons) == 2 and "data-cancel" in buttons[0] and "class='danger'" in buttons[1], buttons


async def test_every_pill_that_sums_up_a_change_the_totals_too_is_a_status_label(stack: Stack) -> None:
    pid = await _proposed(stack)
    page = await _review(stack, f"/proposals/{pid}")
    pills = re.findall(r"<span class='([^']*)'>((?:\d+ changes?|Net [^<]*|\d+ counts? changed))</span>", page)
    assert len(pills) >= 3, pills
    assert all("ui-lbl" in cls.split() for cls, _ in pills), pills


async def test_a_closed_change_with_nothing_to_judge_risk_by_shows_no_risk_label_on_its_page(
    stack: Stack,
) -> None:
    await (await _linked(stack)).aclose()
    _save(stack, "shut")
    _set(stack, "UPDATE proposals SET state = 'rejected' WHERE id = 'shut'")
    panel = (await _review(stack, "/proposals/shut")).split("<aside")[1]
    labels = re.findall(r"<span class='ui-lbl[^']*'[^>]*>(.*?)</span>", panel)
    assert labels and not [x for x in labels if "—" in x or "Risk" in x], labels


async def test_the_line_over_the_apply_button_is_inside_the_buttons_box_so_it_is_never_covered(
    stack: Stack,
) -> None:
    pid = await _proposed(stack)
    page = await _review(stack, f"/proposals/{pid}")
    form = page.split("<form id='applyf'")[1].split("</form>")[0]
    assert "<p class='choice-lead" in form.split("<div class='choice'>")[1]


async def test_the_raw_record_of_a_closed_change_stays_folded_until_tapped(stack: Stack) -> None:
    pid = await _proposed(stack)
    _set(
        stack,
        "UPDATE proposals SET state = 'failed', result_json = ? WHERE id = ?",
        json.dumps({"error": "verify_mismatch"}),
        pid,
    )
    page = await _review(stack, f"/proposals/{pid}")
    folds = re.findall(r"<details class='raw pr-tech'[^>]*>", page)
    assert len(folds) == 1 and "open" not in folds[0].split("class='raw pr-tech'")[1], folds


def test_the_same_files_give_the_same_archive_bytes_whenever_it_is_built(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    built: list[bytes] = []
    for year in (2027, 2031):
        clock = time.struct_time((year, 3, 4, 5, 6, 8, 0, 1, 0))
        monkeypatch.setattr(time, "localtime", lambda *_a, clock=clock: clock)
        built.append(plugin_page.zip_bytes([("a/b.txt", b"same")]))
    monkeypatch.undo()
    assert built[0] == built[1]
    assert zipfile.ZipFile(io.BytesIO(built[0])).read("a/b.txt") == b"same"


async def test_a_pages_scripts_are_told_the_member_had_their_choices_forgotten(stack: Stack) -> None:
    b = await _linked(stack)
    try:
        sent = {"csrf": await b.csrf(), "action": "forget_choices", "confirm": "yes"}
        assert (await b.http.post("/account", data=sent)).status_code == 303
        page = (await b.http.get("/decks/42", headers=NAV)).text
    finally:
        await b.aclose()
    blob = re.search(r"<script id='mtg-prefs' type='application/json'>(.*?)</script>", page)
    assert blob and json.loads(blob.group(1)).get(prefs.FORGOTTEN) is True, blob


async def test_a_notification_list_read_under_way_during_a_write_is_not_kept(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    await (await _linked(stack)).aclose()
    reads: list[str] = []

    async def notifications(decks: Any, sub: str) -> dict[str, Any]:
        reads.append(sub)
        if len(reads) == 1:
            profile_page.forget_list(sub)
        return {"notifications": [], "read": len(reads)}

    monkeypatch.setattr(profile_page.profile, "notifications", notifications)
    profile_page.forget_all(SUB)
    try:
        first = await profile_page.notification_list(stack.gw.decks, SUB)
        second = await profile_page.notification_list(stack.gw.decks, SUB)
        third = await profile_page.notification_list(stack.gw.decks, SUB)
        assert (first["read"], second["read"], third["read"]) == (1, 2, 2)
    finally:
        profile_page.forget_all(SUB)


async def test_a_profile_read_that_fails_after_the_page_stopped_waiting_is_not_reported_as_unread(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    release, raising = asyncio.Event(), asyncio.Event()

    async def read(decks: Any, sub: str) -> dict[str, Any]:
        await release.wait()
        raising.set()
        raise RuntimeError("late failure")

    monkeypatch.setattr(profile_page.profile, "read", read)
    monkeypatch.setattr(profile_page, "PROFILE_WAIT", 0.01)
    loop = asyncio.get_running_loop()
    reported: list[dict[str, Any]] = []
    before = loop.get_exception_handler()
    loop.set_exception_handler(lambda _loop, context: reported.append(context))
    try:
        assert await profile_page.profile_or_none(None, "f09-late") is None
        release.set()
        await asyncio.wait_for(raising.wait(), 5)
        for _ in range(10):
            await asyncio.sleep(0)
        gc.collect()
        await asyncio.sleep(0)
    finally:
        loop.set_exception_handler(before)
    assert not [c for c in reported if "never retrieved" in c.get("message", "")], reported
