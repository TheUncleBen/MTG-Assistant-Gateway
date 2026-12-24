from __future__ import annotations

import asyncio
import dataclasses
import logging
import re
import zlib
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from starlette.responses import PlainTextResponse

from mtg_gateway import decks as decks_mod
from mtg_gateway import folderview as fv
from mtg_gateway import forum, forum_page
from mtg_gateway.archidekt import TurnLock, parse_deck
from mtg_gateway.db import Database
from mtg_gateway.decks import DeckError, applied_text, interrupted_outcome
from mtg_gateway.export_formats import to_arena, to_pdf
from mtg_gateway.forge import ForgeClient
from mtg_gateway.history_view import trend_html
from mtg_gateway.idp_sweep import AuthentikSweep, SweepRefused

from .conftest import Stack, stack_with
from .test_approval_modes import SHIPPED
from .test_companion import NAV, linked_browser
from .test_deck_categories import _cats, _ready
from .test_decks_and_proxy import Browser, call, linked_user, structured
from .test_folder_move_delete import _setup
from .test_folder_view import INFO, ROWS
from .test_forum_page import _contest
from .test_history_page import GOLDFISH_PRECON, store_report
from .test_idp_sweep import USERS, RecordedAuthentik, _settings
from .test_kept_lists_page_membership import finish_late_page, late_pages
from .test_new_card_names import _cards, _catalog
from .test_track_a_batch import _add, _apply, _propose
from .test_track_a_board import _mode

stack_options = stack_with(SHIPPED)
SUB = "user-1"


def _svc(stack: Stack):
    return stack.h.app.state.gateway.decks


async def test_a_turn_handed_to_a_cancelled_waiter_reaches_the_next_one() -> None:
    lock = TurnLock()
    await lock.acquire()
    first = asyncio.create_task(lock.acquire())
    second = asyncio.create_task(lock.acquire())
    await asyncio.sleep(0)
    lock.release()
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    await asyncio.wait_for(second, 1)
    assert lock.locked()


async def test_a_later_change_that_fails_never_deletes_the_copy_an_earlier_one_shares(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    await _mode(h, "manual")
    ids = [await _propose(h, token, _add(n)) for n in ("Arcane Signet", "Opt")]
    before = set(ark.decks)
    real = ark.transport.handler
    patches: list[str] = []

    def second_write_refused(request: httpx.Request) -> httpx.Response:
        if request.method == "PATCH" and "modifyCards" in request.url.path:
            patches.append(request.url.path)
            if len(patches) == 2:
                return httpx.Response(403, json={"detail": "no"})
        return real(request)

    monkeypatch.setattr(ark.transport, "handler", second_write_refused)
    run = await _apply(h, ids)
    assert [a["proposal_id"] for a in run["applied"]] == ids[:1], run
    assert len(patches) == 2
    assert len(set(ark.decks) - before) == 1
    assert ark.deleted == []


async def test_a_restore_whose_result_cannot_be_checked_is_never_reported_as_verified(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _ready(stack)
    ark, svc = stack.ark, _svc(stack)
    edit = await svc.propose(SUB, "42", [{"action": "add", "card_name": "Opt"}])
    done = await svc.apply(SUB, edit["proposal_id"], via="browser")
    restore = await svc.propose_restore(SUB, done["result"]["snapshot_id"])
    real = ark.transport.handler
    wrote: list[str] = []
    swapped: list[int] = []

    def names_swapped_elsewhere_after_the_writes(request: httpx.Request) -> httpx.Response:
        if request.method != "GET":
            wrote.append(request.url.path)
        elif wrote and not swapped and request.url.path == "/api/decks/42/":
            swapped.append(1)
            cats = _cats(ark)
            ramp, maybe = cats["Ramp"], cats["Maybeboard"]
            ramp["name"], maybe["name"] = "Mana", "Ramp"
        return real(request)

    monkeypatch.setattr(ark.transport, "handler", names_swapped_elsewhere_after_the_writes)
    with pytest.raises(DeckError) as exc:
        await svc.apply(SUB, restore["proposal_id"], via="browser")
    assert swapped and exc.value.kind == "verify_mismatch"
    assert "can't get its name “Ramp” back" in str(exc.value)


async def test_renaming_a_waiting_new_deck_does_not_check_its_kept_cards_again(stack: Stack) -> None:
    h = stack.h
    token = await linked_user(stack)
    await _mode(h, "manual")
    _catalog(h, set())
    p = structured(await call(h, token, "propose_new_deck", {"name": "Brew", "cards": _cards("Opt")}))
    assert p["ok"], p
    _catalog(h, {"Opt"})
    args = {"proposal_id": p["proposal_id"], "version": p["version"], "new_deck": {"name": "Better brew"}}
    out = structured(await call(h, token, "amend_proposal", args))
    assert out["ok"] and out["version"] == 2, out


async def test_a_draft_that_cannot_be_worked_out_leaves_the_request_to_go_on_its_own(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = stack.h
    token = await linked_user(stack)
    await _mode(h, "manual")
    first = await _propose(h, token, _add("Arcane Signet"))

    async def cannot(*_a, **_k):
        raise DeckError("invalid", "The waiting change no longer fits the deck.")

    monkeypatch.setattr(_svc(stack), "_amend_on", cannot)
    args = {"deck_id": "42", "changes": _add("Opt")}
    out = structured(await call(h, token, "propose_deck_changes", args))
    assert out["ok"] and out["proposal_id"] != first and "added_to" not in out, out


async def test_a_hold_that_is_only_set_on_reading_still_stops_a_combine(stack: Stack) -> None:
    h = stack.h
    token = await linked_user(stack)
    await _mode(h, "manual")
    base = await _propose(h, token, _add("Arcane Signet"))
    dependent = await _propose(h, token, _add("Opt"), depends_on=[base])
    other = await _propose(h, token, _add("Swamp"))
    h.db.finish_proposal(base, state="rejected")
    out = structured(await call(h, token, "combine_proposals", {"proposal_ids": [dependent, other]}))
    assert out["ok"] is False and "is held" in out["message"], out


@pytest.mark.parametrize(("kind", "served"), [("unavailable", True), ("not_linked", False)])
async def test_the_folders_as_last_read_stand_in_only_when_archidekt_is_too_busy(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, kind: str, served: bool
) -> None:
    await linked_user(stack)
    _setup(stack)
    svc = _svc(stack)
    first = await svc.folder_view(SUB)

    async def fails(*_a, **_k):
        raise DeckError(kind, "No answer.")

    monkeypatch.setattr(svc.folder_trees, "get", fails)
    if served:
        assert await svc.folder_view(SUB, last_read_ok=True) == first
    else:
        with pytest.raises(DeckError):
            await svc.folder_view(SUB, last_read_ok=True)


async def test_a_folder_named_like_the_backup_folder_never_moves_to_the_top_level(stack: Stack) -> None:
    await linked_user(stack)
    ids = _setup(stack)
    svc = _svc(stack)
    name = svc.backup_folder.swapcase()
    stack.ark.folders["alice"] = [f for f in stack.ark.folders["alice"] if f["id"] != ids["backup"]]
    stack.ark.folders["alice"].append({"id": 506, "name": name, "private": False, "parent": ids["archive"]})
    sent = len(stack.ark.mass_updates)
    with pytest.raises(DeckError) as exc:
        await svc.move_folder(SUB, 506, None)
    assert "backup folder" in str(exc.value)
    assert len(stack.ark.mass_updates) == sent


async def test_a_folder_move_archidekt_accepts_but_does_not_make_is_not_called_moved(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    await linked_user(stack)
    ids = _setup(stack)
    svc = _svc(stack)

    async def accepts_and_does_nothing(*_a, **_k):
        return {}

    monkeypatch.setattr(svc.client, "mass_update", accepts_and_does_nothing)
    with pytest.raises(DeckError) as exc:
        await svc.move_folder(SUB, ids["commander"], ids["archive"])
    assert exc.value.kind == "verify_mismatch"


async def test_an_unanswered_folder_delete_is_never_sent_a_second_time(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    await linked_user(stack)
    ids = _setup(stack)
    svc = _svc(stack)
    real = svc.client.delete_folders
    sent: list[list[int]] = []

    async def first_unanswered(token, folder_ids):
        sent.append(folder_ids)
        if len(sent) == 1:
            raise DeckError("unavailable", "Archidekt did not answer in time.", sent=True)
        return await real(token, folder_ids)

    monkeypatch.setattr(svc.client, "delete_folders", first_unanswered)
    with pytest.raises(DeckError) as exc:
        await svc.delete_folder(SUB, ids["precons"], "Precons", {"decks": 1, "packages": 1, "folders": 0})
    assert exc.value.kind == "unknown"
    assert len(sent) == 1


@pytest.mark.parametrize("stale", ["packages", "folders"])
async def test_a_folder_delete_needs_every_count_the_member_saw_to_still_match(
    stack: Stack, stale: str
) -> None:
    await linked_user(stack)
    ids = _setup(stack)
    shown = {"decks": 3, "packages": 1, "folders": 2}
    shown[stale] -= 1
    with pytest.raises(DeckError) as exc:
        await _svc(stack).delete_folder(SUB, ids["commander"], "Commander", shown)
    assert exc.value.kind == "changed"
    assert stack.ark.folder_deletes == []


async def test_part_of_a_tag_name_is_refused_with_the_close_one_not_taken_for_it(stack: Stack) -> None:
    token = await linked_user(stack)
    args = {"deck_id": "42", "details": {"add_tags": ["Spic"]}}
    out = structured(await call(stack.h, token, "propose_deck_details", args))
    assert out["ok"] is False and "Spicy" in out["message"], out


def test_a_finish_change_to_one_row_is_checked_on_that_row_alone() -> None:
    rows = [
        SimpleNamespace(name="Sol Ring", card_id=1, relation_id=10, modifier="Foil"),
        SimpleNamespace(name="Sol Ring", card_id=1, relation_id=11, modifier="Normal"),
    ]
    deck = SimpleNamespace(main_cards=rows, side_cards=[])
    spec = {"name": "Sol Ring", "modifier": "Foil", "relation_ids": [10]}
    assert decks_mod._printing_mismatches(deck, [spec]) == []


def test_a_new_updated_time_alone_does_not_make_a_deck_count_as_changed(stack: Stack) -> None:
    deck = parse_deck(stack.ark.decks[42])
    later = dataclasses.replace(deck, updated_at="2031-05-05T10:00:00Z")
    assert decks_mod._content_key(later) == decks_mod._content_key(deck)


def test_an_interrupted_apply_that_never_noted_its_writes_may_have_written() -> None:
    assert interrupted_outcome({"error": "interrupted"}) == "may"


def test_a_backup_copy_that_is_gone_is_not_said_to_be_there() -> None:
    result = {"backup_deck_id": "77"}
    gone = applied_text("action", {"action": "delete_deck"}, result, backup_gone=True)
    there = applied_text("action", {"action": "delete_deck"}, result)
    assert "backup copy" in there
    assert "backup copy" not in gone and "snapshot" in gone.lower()


def test_an_arena_export_lists_a_companion_once_not_in_the_sideboard_too(stack: Stack) -> None:
    stack.ark.add_side_row(42, "Opt", 1, category="Companion")
    text = to_arena(parse_deck(stack.ark.decks[42]))
    holding = [b.split("\n")[0] for b in text.split("\n\n") if re.search(r"^1 Opt\b", b, re.M)]
    assert holding == ["Companion"], text


def test_every_reference_in_the_exported_pdf_points_at_the_object_it_names(stack: Stack) -> None:
    data = to_pdf(parse_deck(stack.ark.decks[42]))
    objects = dict((int(n), body) for n, body in re.findall(rb"(\d+) 0 obj\n(.*?)\nendobj\n", data, re.S))

    def at(pattern: bytes, body: bytes) -> bytes:
        found = re.search(pattern + rb" (\d+) 0 R", body)
        assert found, (pattern, body)
        return objects[int(found.group(1))]

    catalog = at(rb"/Root", data)
    assert b"/Type /Catalog" in catalog
    pages = at(rb"/Pages", catalog)
    assert b"/Type /Pages" in pages
    kids = re.findall(rb"(\d+) 0 R", pages.split(b"[")[1].split(b"]")[0])
    assert kids
    for kid in kids:
        page = objects[int(kid)]
        assert b"/Type /Page " in page
        assert at(rb"/Parent", page) == pages
        assert zlib.decompress(at(rb"/Contents", page).split(b"stream\n")[1].rsplit(b"\nendstream")[0])
        assert b"/Helvetica " in at(rb"/F1", page)


def test_a_search_of_every_folder_shows_no_count_beside_the_open_folders_name() -> None:
    plain = fv.arrange(ROWS, INFO, folder_id=10, q="", order="updated")
    found = fv.arrange(ROWS, INFO, folder_id=10, q="brew", order="updated")
    assert "ui-sub" in fv.folder_head_html(plain)
    assert "ui-sub" not in fv.folder_head_html(found)


def test_a_private_folders_tile_has_one_icon_so_the_menu_has_the_end_to_itself() -> None:
    tile = {"id": 5, "name": "Brews", "private": True, "decks": 1, "subfolders": 0, "where": ""}
    html = fv.folder_tile_html(tile, order="updated")
    link = html.split("<a ")[1].split("</a>")[0]
    assert link.count("<svg") == 1 and "Private folder" in link, link


@pytest.mark.parametrize(
    ("first", "second"),
    [((1, 0), (2, 5)), ((1, 4), (1, 0))],
    ids=["more free places beat a shorter queue", "equal places go to the shorter queue"],
)
async def test_a_new_run_goes_to_the_forge_copy_with_most_room(
    first: tuple[int, int], second: tuple[int, int]
) -> None:
    load = {"10.0.9.1": first, "10.0.9.2": second}

    def handler(request: httpx.Request) -> httpx.Response:
        free, queued = load[request.url.host]
        return httpx.Response(200, json={"status": "ok", "free_places": free, "queued": queued})

    async def addresses(_host: str, _port: int) -> list[str]:
        return list(load)

    client = ForgeClient("http://forge.test:8000", transport=httpx.MockTransport(handler), resolver=addresses)
    _copy, url, copies = await client.pick()
    assert (url, copies) == ("http://10.0.9.2:8000", 2)


async def test_callers_waiting_on_one_forge_health_probe_do_not_probe_again() -> None:
    probes: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        probes.append(request.url.path)
        await asyncio.sleep(0.02)
        return httpx.Response(200, json={"status": "ok"})

    client = ForgeClient("http://forge.test", transport=httpx.MockTransport(handler))
    assert await asyncio.gather(client.healthy(), client.healthy(), client.healthy()) == [True] * 3
    assert probes == ["/health"]


async def test_an_unlinked_members_forum_read_is_refused_once_their_budget_is_used(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc = _svc(stack)
    monkeypatch.setattr(svc, "budget_refusal", lambda _sub: "Your actions are used up.")
    sent = len(stack.ark.calls)
    with pytest.raises(DeckError) as exc:
        await forum.threads(svc, "nobody-linked", "Archidekt", "General")
    assert exc.value.kind == "rate_limited"
    assert len(stack.ark.calls) == sent


async def test_the_memory_of_thread_sections_drops_the_oldest_past_its_limit(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    await linked_user(stack)
    svc = _svc(stack)
    monkeypatch.setattr(forum, "_IN_SECTION", {})
    monkeypatch.setattr(forum, "IN_SECTION_MAX", 2)
    await forum.sections(svc, SUB)
    listed = await forum.threads(svc, SUB, "Archidekt", "General")
    ids = [t["id"] for t in listed["threads"]]
    assert len(ids) == 3, listed
    assert forum.in_section(ids[0]) is None
    assert forum.in_section(ids[1]) and forum.in_section(ids[2])


async def test_on_a_phone_a_thread_rows_author_is_named_once_in_the_second_line(stack: Stack) -> None:
    b = Browser(stack.h)
    await b.login("/forum")
    try:
        page = (await b.http.get("/forum/Archidekt/General")).text
    finally:
        await b.aclose()
    row = re.search(r"<a class='tr' href='/forum/thread/700002'.*?</a>", page, re.S).group(0)
    after = row.split("<span class='sub'>")[1]
    owner_cells = re.findall(r"<span class='md-hide'>(amy)</span>", after)
    assert owner_cells == ["amy"], row
    assert "<span>amy</span><span class='md-hide" not in row


async def test_withdrawing_a_contest_entry_opens_a_box_before_anything_can_be_sent(
    stack: Stack,
) -> None:
    await linked_user(stack)
    ark = stack.ark
    _contest(ark)
    ark.account.entries[700007] = [
        {"id": 1, "deck": {"id": 42, "name": "Mine"}, "owner": {"id": ark._user_id("alice")}}
    ]
    b = Browser(stack.h)
    await b.login("/forum")
    try:
        page = (await b.http.get("/forum/thread/700007")).text
    finally:
        await b.aclose()
    opener = re.search(r"<a class='btn btn-outline-danger'[^>]*>", page)
    assert opener and "data-box-open='withdraw'" in opener.group(0), page
    sends = [m.start() for m in re.finditer(r"value='withdraw'", page)]
    assert len(sends) == 1 and sends[0] > page.index("id='withdraw'")


async def test_an_unlinked_member_asked_to_sign_in_gets_plain_words_and_the_link_button(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def wants_sign_in(*_a, **_k):
        raise DeckError("auth", "Sign in at https://gateway.example.test/link to read this.")

    monkeypatch.setattr(forum, "thread", wants_sign_in)
    b = Browser(stack.h)
    await b.login("/forum")
    try:
        r = await b.http.get("/forum/thread/700001")
    finally:
        await b.aclose()
    assert r.status_code == 200, r.text
    assert forum_page.link_strip_html(failed=True) in r.text
    assert "gateway.example.test/link" not in r.text


async def test_a_history_entrys_own_page_does_not_draw_its_heading_twice(stack: Stack) -> None:
    token = await linked_user(stack)
    await _mode(stack.h, "manual")
    pid = await _propose(stack.h, token, _add("Opt"))
    await _apply(stack.h, [pid])
    b = Browser(stack.h)
    await b.login("/history")
    try:
        page = (await b.http.get(f"/history?open=p-{pid}", headers=NAV)).text
    finally:
        await b.aclose()
    assert re.search(r"<div class='dh panel-only'", page), page


def test_one_report_draws_no_trend() -> None:
    metric = {
        "key": "land_count",
        "label": "Lands",
        "unit": "",
        "reports": 1,
        "first": 36,
        "latest": 36,
        "change": 0,
        "first_at": 0,
        "latest_at": 0,
    }
    trend = {"reports": 1, "metrics": [metric], "series": [{"report_id": "a", "taken_at": 0}]}
    try:
        drawn = trend_html(trend)
    except ValueError as raised:
        drawn = repr(raised)
    assert drawn == ""


async def test_the_trend_line_draws_only_the_reports_run_with_the_latest_settings(stack: Stack) -> None:
    b = await linked_browser(stack)
    db = stack.h.db
    store_report(db, SUB, "rep_c1", taken_at=1_700_000_000)
    sixty = {"_run": {"mode": "constructed", "games": 300}}
    store_report(db, SUB, "rep_s1", taken_at=1_700_100_000, stats=sixty, goldfish=GOLDFISH_PRECON)
    store_report(db, SUB, "rep_s2", taken_at=1_700_200_000, stats=sixty)
    try:
        page = (await b.http.get("/history?deck_id=42", headers=NAV)).text
    finally:
        await b.aclose()
    lines = [li for li in re.findall(r"<li class='tmetric'>.*?</li>", page, re.S) if "left out" in li]
    assert lines
    for li in lines:
        assert len(re.search(r"points='([^']*)'", li).group(1).split()) == 2, li


async def test_an_error_page_from_authentik_never_reaches_the_message_or_the_log(
    tmp_path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    ak = RecordedAuthentik()
    ak.override = {USERS: httpx.Response(500, text="private-body-marker")}
    db = Database(tmp_path / "gw.sqlite")
    async with ak.client() as http:
        with pytest.raises(SweepRefused) as exc:
            await AuthentikSweep(_settings(), db, None, http=http).run_once()
    assert "500" in str(exc.value)
    assert "private-body-marker" not in str(exc.value) + caplog.text


async def test_a_finished_late_page_is_served_once_and_never_replayed(stack: Stack) -> None:
    runs: list[int] = []
    go = asyncio.Event()

    async def app(scope: Any, receive: Any, send: Any) -> None:
        runs.append(1)
        await go.wait()
        await PlainTextResponse(f"run {len(runs)}")(scope, receive, send)

    async with late_pages(stack, app) as (b, http):
        await finish_late_page(b, await http.get("/notifications"), go)
        assert (await http.get("/notifications")).text == "run 1"
        assert (await http.get("/notifications")).text == "run 2"
