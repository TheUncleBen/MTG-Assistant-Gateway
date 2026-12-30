from __future__ import annotations

import asyncio
import html
import logging
import re
import time
from pathlib import Path

import httpx
import pytest
from pydantic import TypeAdapter

from mtg_gateway import modes, notify, smallpage, summary
from mtg_gateway.archidekt import FORMAT_IDS
from mtg_gateway.scan import service as scan_service
from mtg_gateway.scan import store as scan_store
from mtg_gateway.scan.scryfall import ScryfallClient
from mtg_gateway.schemas import DeckFormat

from . import conftest
from .conftest import CLIENT_SECRET, FakeIdP, Harness, Stack, StackOptions, make_settings, open_stack, running
from .fake_scryfall import FakeScryfall
from .test_admin import NAVIGATE, _with_admin, admin_browser
from .test_decks_and_proxy import Browser, call, linked_user, mcp_token, structured
from .test_scan import api
from .test_social_layout import linked, post
from .test_watchlist import TOKEN, _options

SCAN = StackOptions(settings={}, archidekt=None, scryfall=True)
NAV = {"Sec-Fetch-Mode": "navigate", "Accept": "text/html"}


@pytest.fixture
async def scan(tmp_path: Path, idp: FakeIdP):
    async with open_stack(tmp_path, idp, SCAN) as st:
        yield st


def _scryfall_with(st: Stack, handler) -> None:
    st.gw.scan.scryfall = ScryfallClient(
        "https://scryfall.test",
        min_interval=0.0,
        http=httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://scryfall.test"),
    )


async def test_two_requests_to_scryfall_are_at_least_100_ms_apart_unless_told_otherwise() -> None:
    sf = FakeScryfall()
    sent: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(time.monotonic())
        return sf.handle(request)

    client = ScryfallClient(
        "https://scryfall.test",
        http=httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://scryfall.test"),
    )
    await client.collection([{"name": "Sol Ring"}])
    await client.collection([{"name": "Cultivate"}])
    assert len(sent) == 2 and sent[1] - sent[0] >= 0.095, sent


async def test_a_rate_limit_while_swapping_printings_keeps_scryfalls_choice(scan: Stack) -> None:
    sf = scan.sf
    refused: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/cards/search":
            refused.append(request.url.path)
            return httpx.Response(429, headers={"Retry-After": "30"}, json={"object": "error"})
        return sf.handle(request)

    _scryfall_with(scan, handler)
    token = await mcp_token(scan.h)
    out = structured(await call(scan.h, token, "resolve_cards", {"cards": ["Swamp", "Island"]}))
    assert refused and out["ok"] is True, out
    assert [(c["status"], c["card"]["set"] != "fdn") for c in out["cards"]] == [("exact", True)] * 2


async def test_a_crashing_art_matcher_never_breaks_resolving_a_card(scan: Stack) -> None:
    async def matcher(inp, card):
        raise RuntimeError("the second opinion fell over")

    scan.gw.scan.art_matcher = matcher
    token = await mcp_token(scan.h)
    result = await call(scan.h, token, "resolve_cards", {"cards": [{"name": "Sol Ring", "art_hash": "ab"}]})
    assert result.get("isError") is not True, result
    assert structured(result)["cards"][0]["card"]["name"] == "Sol Ring"


async def test_past_the_session_limit_a_new_scan_is_refused_and_none_is_deleted(
    scan: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(scan_store, "MAX_SESSIONS_PER_USER", 2)
    monkeypatch.setattr(scan_service, "MAX_SESSIONS_PER_USER", 2)
    token = await mcp_token(scan.h)

    async def save(name: str) -> dict:
        return structured(
            await call(scan.h, token, "save_scan_session", {"name": name, "cards": ["Sol Ring"]})
        )

    first = await save("first")
    assert first["ok"] is True and (await save("second"))["ok"] is True
    third = await save("third")
    assert third["ok"] is False and third["error"] == "full", third
    assert "You have 2 saved scans" in third["message"] and "Delete one under Sessions" in third["message"]
    listed = structured(await call(scan.h, token, "list_scan_sessions"))["sessions"]
    assert sorted(s["name"] for s in listed) == ["first", "second"]


async def test_a_name_never_looked_up_is_reported_as_busy_not_as_no_such_card(
    scan: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = {"now": 1000.0}

    class SlowClock:
        monotonic = staticmethod(lambda: clock["now"])
        time = staticmethod(time.time)

    def slow(request: httpx.Request) -> httpx.Response:
        clock["now"] += 100.0
        return scan.sf.handle(request)

    monkeypatch.setattr(scan_service, "time", SlowClock)
    _scryfall_with(scan, slow)
    token = await mcp_token(scan.h)
    out = structured(await call(scan.h, token, "card_printings", {"name": "Sol Rng"}))
    assert out["ok"] is False and out["error"] == "busy" and out["retry_in"] > 0, out
    assert "not looked up" in out["message"], out


async def test_the_assistant_gets_no_prices_that_only_the_scan_page_draws(scan: Stack) -> None:
    token = await mcp_token(scan.h)
    resolved = structured(await call(scan.h, token, "resolve_cards", {"cards": ["Sol Ring"]}))
    printings = structured(await call(scan.h, token, "card_printings", {"name": "Sol Ring"}))
    assert resolved["cards"][0]["card"]["name"] == "Sol Ring" and printings["cards"]
    for card in [resolved["cards"][0]["card"], *printings["cards"]]:
        assert "prices" not in card, card
    b = Browser(scan.h)
    await b.login()
    page = await api(b, "POST", "/scan/api/resolve", {"cards": [{"name": "Sol Ring"}]})
    assert page.json()["cards"][0]["card"]["prices"]
    await b.aclose()


async def test_a_line_that_was_not_a_card_is_named_to_the_assistant(scan: Stack) -> None:
    token = await mcp_token(scan.h)
    junk = "z" * 400
    out = structured(await call(scan.h, token, "resolve_cards", {"text": f"1 Sol Ring\n{junk}"}))
    assert out["ok"] is True and len(out["cards"]) == 1
    assert out["unread_lines"] == [junk[:80]]


async def test_a_finish_in_capitals_and_spaces_is_read_as_the_finish(stack: Stack) -> None:
    token = await linked_user(stack)
    changes = [{"action": "add", "card_name": "Arcane Signet", "finish": " Foil "}]
    result = await call(stack.h, token, "propose_deck_changes", {"deck_id": "42", "changes": changes})
    assert result.get("isError") is not True and structured(result)["ok"] is True, result


@pytest.mark.parametrize("name", sorted(FORMAT_IDS))
def test_every_format_archidekt_takes_is_accepted_however_it_is_cased(name: str) -> None:
    assert TypeAdapter(DeckFormat).validate_python(f" {name.upper()} ") == name


async def test_a_40_character_label_with_its_colour_suffix_is_accepted(stack: Stack) -> None:
    token = await linked_user(stack)
    label = "L" * 40 + ",#ff0000"
    changes = [{"action": "set_label", "card_name": "Forest", "label": label}]
    result = await call(stack.h, token, "propose_deck_changes", {"deck_id": "42", "changes": changes})
    assert result.get("isError") is not True and structured(result)["ok"] is True, result


async def test_settings_help_names_semi_auto_as_the_choice_list_shows_it(
    tmp_path: Path, idp: FakeIdP
) -> None:
    settings = make_settings(tmp_path, required_group="mtg-users", admin_group="mtg-admins")
    async with running(_with_admin(Harness(settings, idp))) as h:
        b = await admin_browser(h)
        page = html.unescape((await b.http.get("/admin/settings", headers=NAVIGATE)).text)
        await b.aclose()
    shown = modes.MODE_LABELS["semi"]
    assert re.search(rf">\s*{re.escape(shown)}\s*<", page), shown
    row = page.split("id='s-row-auto_apply_max_rows'", 1)[1].split("id='s-row-", 1)[0]
    assert f"\u201c{shown}\u201d" in row, row


async def test_a_refused_client_secret_is_not_explained_to_the_member(
    gw: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(conftest, "CLIENT_SECRET", "rotated-at-the-provider")
    start = await gw.http.get("/login", params={"next": "/decks"})
    r = await gw.callback(await gw.idp_leg(start))
    assert r.status_code == 500 and "tell the person who runs this gateway" in r.text
    main = html.unescape(r.text[r.text.index("<body") :]).lower()
    for word in ("secret", "id token", "oidc", "invalid_client", CLIENT_SECRET):
        assert word not in main, word


async def test_an_expired_form_is_refused_in_plain_words(gw: Harness) -> None:
    b = Browser(gw)
    await b.login()
    r = await b.http.post("/proposals/select", data={"action": "apply", "pick": "p1", "csrf": "stale"})
    await b.aclose()
    assert r.status_code == 403
    said = re.findall(r"<p(?: [^>]*)?>(.*?)</p>", r.text)
    assert any("Reload the page and try again" in p for p in said), said
    for word in ("csrf", "403", "token", "mismatch"):
        assert word not in " ".join(said).lower(), word
    assert smallpage.FORM_EXPIRED in html.unescape(r.text)


async def test_a_delete_archidekt_did_not_carry_out_is_not_called_a_refused_request(stack: Stack) -> None:
    b = await linked(stack)
    stack.ark.private.discard(43)
    made = await post(b, "/social/api/decks/43/comments", {"text": "Mine."})
    cid = made.json()["comment"]["id"]
    real = stack.ark.transport.handler

    def keeps(request: httpx.Request) -> httpx.Response:
        if request.method == "DELETE":
            return httpx.Response(204)
        return real(request)

    stack.ark.transport.handler = keeps
    r = await b.http.delete(f"/social/api/decks/43/comments/{cid}", headers={"X-CSRF-Token": await b.csrf()})
    await b.aclose()
    assert r.json()["error"] == "verify_mismatch", r.text
    assert r.status_code >= 500, r.status_code


async def test_a_comment_just_posted_is_found_on_the_last_page_of_a_long_thread(stack: Stack) -> None:
    b = await linked(stack)
    stack.ark.private.discard(43)
    stack.ark.comments[300043] = [
        {
            "id": 555000 + i,
            "text": f"Older {i}.",
            "owner": {"id": 78, "username": "amy", "avatar": None, "frame": None},
            "parent": 300043,
            "originalPost": 300043,
            "createdAt": "2026-10-10T12:00:00Z",
            "editedAt": None,
            "points": 10 - i,
            "userInput": 0,
            "childrenCount": 0,
            "children": {"count": 0, "results": []},
            "archived": False,
            "locked": False,
            "type": 4,
        }
        for i in range(6)
    ]
    stack.ark.comment_page_size = 2
    made = await post(b, "/social/api/decks/43/comments", {"text": "Mine."})
    cid = made.json()["comment"]["id"]
    r = await b.http.patch(
        f"/social/api/decks/43/comments/{cid}",
        json={"text": "Mine, edited."},
        headers={"X-CSRF-Token": await b.csrf()},
    )
    await b.aclose()
    assert r.status_code == 200, r.text


@pytest.fixture
async def pushing(tmp_path: Path, idp: FakeIdP):
    async with open_stack(tmp_path, idp, _options(ntfy_url="https://ntfy.test", ntfy_token=TOKEN)) as st:
        yield st


def _wants_summaries(st: Stack, sub: str) -> None:
    st.gw.db.upsert_user(sub, email=f"{sub}@example.test", name=sub, preferred_username=sub, groups=[])
    notify.save_prefs(
        st.gw.db, sub, ntfy_topic=notify.new_topic(st.gw.db, sub), ntfy_on=True, summary_every="daily"
    )


async def test_one_members_failing_summary_does_not_stop_the_others(
    pushing: Stack, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    for sub in ("m-one", "m-two"):
        _wants_summaries(pushing, sub)
    service = pushing.gw.summaries
    real = service.build
    tried: list[str] = []

    def build(sub: str, period: str):
        tried.append(sub)
        if len(tried) == 1:
            raise RuntimeError("this member's data is odd")
        return real(sub, period)

    monkeypatch.setattr(service, "build", build)
    with caplog.at_level(logging.ERROR):
        sent = await service.send_due("2026-10-12")
    assert sent == 1 and len(tried) == 2 and len(pushing.ntfy.messages) == 1


def test_the_summary_notification_counts_watched_decks_without_naming_them() -> None:
    said = summary.short_text(
        {
            "cards": [],
            "decks": [{"name": "Grandmas Secret Brew", "from": 10.0, "to": 12.0}],
            "reports_finished": [],
            "proposals_waiting": 0,
            "proposals_applied": 0,
        }
    )
    assert "1 watched deck" in said and "Secret Brew" not in said, said


async def test_noting_a_visit_where_no_loop_runs_schedules_nothing_and_does_not_fail(stack: Stack) -> None:
    sync = stack.gw.sync
    assert sync.enabled
    before = len(stack.ark.calls)
    await asyncio.to_thread(sync.opened, "user-1")
    assert len(stack.ark.calls) == before


async def test_a_surprise_error_for_one_member_never_stops_the_deck_check_round(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    sync = stack.gw.sync
    checked: list[str] = []

    async def odd(sub: str):
        checked.append(sub)
        raise RuntimeError("nobody expected this")

    monkeypatch.setattr(stack.gw.decks, "sync_deck_list", odd)
    monkeypatch.setattr(stack.gw.db, "pending_baselines", lambda: [{"owner_sub": s} for s in ("a", "b")])
    for sub in ("a", "b"):
        stack.gw.db.upsert_user(sub, email=f"{sub}@example.test", name=sub, preferred_username=sub, groups=[])
        stack.gw.db.save_link(sub, username=sub, user_id="7", secret_enc="sealed")
    with caplog.at_level(logging.ERROR):
        assert await sync.run_round() == 2
    assert checked == ["a", "b"]
