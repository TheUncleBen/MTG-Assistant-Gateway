from __future__ import annotations

import asyncio
import datetime
import email.utils
import hashlib
import json
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from mtg_gateway import alerts_push, app_page
from mtg_gateway.approve import apply_on_review_page
from mtg_gateway.archidekt import (
    ArchidektClient,
    ArchidektError,
    Pacer,
    answer_lost,
    apply_writes,
    find_user,
    parse_deck,
    removed_rows,
    retry_after_seconds,
)
from mtg_gateway.db import Database
from mtg_gateway.decks import DeckService

from .conftest import Stack, make_settings
from .fake_archidekt import FakeArchidekt, log_row
from .test_alerts_push import SUB, _arrive, _note, _pushed, _quick, _round, _set_up, stack_options

__all__ = ["_quick", "stack_options"]


async def test_a_session_rejected_during_a_background_alerts_look_never_unlinks(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    b, watch = await _set_up(stack)
    try:
        await _round(watch)
        before = stack.h.db.get_link(SUB)
        monkeypatch.setattr(
            stack.ark.transport, "handler", lambda req: httpx.Response(401, json={"detail": "no"})
        )
        await _round(watch)
        after = stack.h.db.get_link(SUB)
        assert after is not None and after["secret_enc"] == before["secret_enc"]
    finally:
        await b.aclose()


async def test_what_the_bell_showed_while_the_list_was_read_is_not_pushed(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    b, watch = await _set_up(stack)
    try:
        await _round(watch)
        _arrive(stack, _note("bob replied", selfId=7))
        client = stack.gw.decks.client
        real = client.notifications

        async def read_while_the_bell_is_open(token: str, uid: int):
            rows = await real(token, uid)
            alerts_push.seen_in_bell(stack.h.db, SUB, uid, alerts_push.profile.notification_rows(rows))
            return rows

        monkeypatch.setattr(client, "notifications", read_while_the_bell_is_open)
        await _round(watch)
        assert _pushed(stack) == []
    finally:
        await b.aclose()


async def test_a_push_that_blows_up_is_not_sent_again_because_state_was_saved_first(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    b, watch = await _set_up(stack)
    try:
        await _round(watch)
        _arrive(stack, _note("bob replied", selfId=7))
        tried = []

        async def dies(*args: object, **kwargs: object) -> None:
            tried.append(args)
            raise RuntimeError("the process stopped here")

        monkeypatch.setattr(watch.notifier, "send", dies)
        await _round(watch)
        await _round(watch)
        assert len(tried) == 1
    finally:
        await b.aclose()


async def test_alerts_are_pushed_oldest_first_so_the_newest_is_on_top(stack: Stack) -> None:
    b, watch = await _set_up(stack)
    try:
        await _round(watch)
        _arrive(stack, _note("newer", selfId=2), _note("older", selfId=1))
        await _round(watch)
        assert [m["message"] for m in _pushed(stack)] == ["older", "newer"]
    finally:
        await b.aclose()


def test_assetlinks_vouch_for_the_package_of_the_shipped_app_not_the_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / app_page.APK_NAME).write_bytes(b"PK")
    meta = {"cert_sha256": hashlib.sha256(b"cert").hexdigest(), "package_name": "com.example.deckapp"}
    (tmp_path / app_page.META_NAME).write_text(json.dumps(meta))
    monkeypatch.setattr(app_page, "IMAGE_APP_DIR", tmp_path)
    (statement,) = app_page.assetlinks()
    assert statement["target"]["package_name"] == "com.example.deckapp"


@pytest.mark.parametrize("ended", ["rejected", "failed", "expired"])
async def test_a_proposal_that_left_pending_without_applying_is_not_ok(ended: str) -> None:
    state = {"state": "pending", "review_url": "https://mtg.test/proposals/p1", "proposal_id": "p1"}

    async def elicit_url(*_args: object) -> SimpleNamespace:
        return SimpleNamespace(action="accept")

    async def done(_id: str) -> None:
        return None

    async def sleep(_n: float) -> None:
        state["state"] = ended

    url = SimpleNamespace(url=SimpleNamespace(), form=None)
    ctx = SimpleNamespace(
        client_capabilities=SimpleNamespace(elicitation=url),
        elicit_url=elicit_url,
        session=SimpleNamespace(send_elicit_complete=done),
    )
    out = await apply_on_review_page(
        ctx, lambda: dict(state), wait_seconds=30, poll_seconds=0.01, sleep=sleep
    )
    assert out["state"] == ended and out["ok"] is False


def test_only_the_first_category_decides_whether_a_card_counts_in_the_price() -> None:
    deck = parse_deck(
        {
            "id": 1,
            "name": "d",
            "categories": [
                {"id": 1, "name": "Ramp", "includedInDeck": True, "includedInPrice": True},
                {"id": 2, "name": "Proxies", "includedInDeck": True, "includedInPrice": False},
            ],
            "cards": [
                {
                    "id": i,
                    "quantity": 1,
                    "categories": categories,
                    "card": {"id": i, "oracleCard": {"name": name}},
                }
                for i, name, categories in (
                    (1, "Sol Ring", ["Ramp", "Proxies"]),
                    (2, "Opt", ["Proxies", "Ramp"]),
                )
            ],
        }
    )
    assert {c.name: deck.counts_in_price(c) for c in deck.cards} == {"Sol Ring": True, "Opt": False}


def test_a_retry_after_date_ending_minus_0000_is_utc_not_the_servers_local_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    at = datetime.datetime(2026, 10, 21, 7, 28, tzinfo=datetime.UTC).timestamp()
    stamp = email.utils.formatdate(at).replace("+0000", "-0000")
    assert stamp.endswith("-0000")
    monkeypatch.setenv("TZ", "XXX-5")
    time.tzset()
    try:
        assert retry_after_seconds(stamp, now=at - 60) == 60.0
    finally:
        monkeypatch.undo()
        time.tzset()


def _client(handler) -> ArchidektClient:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return ArchidektClient("https://ark.test/api", "t", Pacer(0.0), http=http)


@pytest.mark.parametrize(("status", "taken"), [(200, True), (201, True), (400, False)])
async def test_a_write_answered_2xx_with_an_unreadable_body_may_have_been_taken(
    status: int, taken: bool
) -> None:
    client = _client(lambda req: httpx.Response(status, content=b"<html>oops"))
    progress: dict = {}
    reset = apply_writes.set(progress)
    try:
        with pytest.raises(ArchidektError) as e:
            await client.modify_cards("x", "42", [])
    finally:
        apply_writes.reset(reset)
    assert answer_lost(e.value) is taken
    assert progress.get("answer_lost", False) is taken


@pytest.mark.parametrize("cut", [asyncio.CancelledError, RuntimeError])
async def test_a_write_cut_off_mid_flight_marks_the_apply_as_written(cut: type[BaseException]) -> None:
    def dies(req: httpx.Request) -> httpx.Response:
        raise cut()

    progress: dict = {}
    reset = apply_writes.set(progress)
    try:
        with pytest.raises(cut):
            await _client(dies).modify_cards("x", "42", [])
    finally:
        apply_writes.reset(reset)
    assert progress.get("deck_written") is True


@pytest.mark.parametrize("status", [403, 409, 422])
async def test_a_token_refresh_refused_for_another_reason_is_only_unavailable(status: int) -> None:
    client = _client(lambda req: httpx.Response(status, json={"detail": "no"}))
    with pytest.raises(ArchidektError) as e:
        await client.refresh("ref-x")
    assert e.value.kind == "unavailable"


async def test_a_printing_id_that_answers_with_another_card_is_left_out() -> None:
    ark = FakeArchidekt()
    client = ArchidektClient("https://archidekt.com/api", "test", Pacer(0.0), http=ark.client())
    token = (await client.login("alice", "pw-alice"))["access"]
    sol_ring = "58b26011-e103-45c4-a253-900f4e6b2eeb"
    assert (await client.printings_by_uids(token, {sol_ring: "Sol Ring"}))[sol_ring]["id"] == 91043
    assert await client.printings_by_uids(token, {sol_ring: "Swamp"}) == {}


async def test_a_change_log_sent_as_a_bare_list_is_read_too() -> None:
    rows = [log_row("add", "Sol Ring", {"quantity": 1, "categories": []})]
    log = await _client(lambda req: httpx.Response(200, json=rows)).deck_logs("x", "42")
    assert [e["what"] for e in log["entries"]] == ["Added 1 Sol Ring"] and log["has_more"] is False


def _removed(*rows: dict) -> list[dict]:
    return removed_rows(parse_deck({"id": 1, "name": "d", "cards": list(rows)}))


@pytest.mark.parametrize("rid", [None, "7", True])
def test_a_removed_row_without_a_numeric_id_cannot_be_offered_for_removal(rid: object) -> None:
    gone = {"deletedAt": "2026-10-20T09:00:00Z"}
    assert [r["relation_id"] for r in _removed({**gone, "id": rid}, {**gone, "id": 5})] == [5]


def test_removed_cards_are_listed_newest_removal_first() -> None:
    rows = _removed(
        {"id": 1, "deletedAt": "2026-10-19T09:00:00Z"},
        {"id": 2, "deletedAt": "2026-10-21T09:00:00Z"},
        {"id": 3, "deletedAt": "2026-10-20T09:00:00Z"},
    )
    assert [r["relation_id"] for r in rows] == [2, 3, 1]


def test_the_pages_own_user_wins_over_one_named_deeper_in_a_list() -> None:
    data = {"feed": {"featured": {"username": "bo", "id": 1}}, "user": {"username": "bo", "id": 2}}
    assert find_user(data, "bo") == {"username": "bo", "id": 2}


def _bodies() -> tuple[list[dict], ArchidektClient]:
    sent: list[dict] = []

    def handler(req: httpx.Request) -> httpx.Response:
        sent.append(json.loads(req.content))
        return httpx.Response(200, json={})

    return sent, _client(handler)


async def test_a_binder_tag_is_sent_under_the_names_archidekt_takes() -> None:
    sent, client = _bodies()
    tag = {"id": 7, "name": "Trade", "color": "#ff0000", "kept_by_archidekt": 3}
    await client.update_collection_tag("x", tag)
    await client.create_collection_tag("x", "n" * 32, "#00ff00")
    assert sent == [
        {"tagname": "Trade", "tagcolor": "#ff0000"},
        {"tagname": "n" * 32, "tagcolor": "#00ff00"},
    ]
    with pytest.raises(ArchidektError, match="Binder tag name must be 1 to 32 characters"):
        await client.create_collection_tag("x", "n" * 33, "#00ff00")
    assert len(sent) == 2


async def test_a_custom_card_sends_only_the_fields_the_sites_form_sends() -> None:
    sent, client = _bodies()
    card = {"frontName": "Test Beast", "frontTypes": ["Creature"], "somethingElse": "x", "gameId": 3}
    await client.update_custom_card("x", 9, card, 77)
    assert sent[0]["frontName"] == "Test Beast"
    assert "somethingElse" not in sent[0] and "gameId" not in sent[0]


def test_a_stand_in_client_without_write_listeners_still_makes_a_deck_service(tmp_path: Path) -> None:
    try:
        DeckService(make_settings(tmp_path), Database(tmp_path / "t.sqlite"), SimpleNamespace())
        refused = None
    except AttributeError as raised:
        refused = raised
    assert refused is None, refused
