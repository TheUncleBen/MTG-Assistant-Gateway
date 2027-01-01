from __future__ import annotations

import asyncio
import contextlib
import contextvars
import json
import re
from collections.abc import Callable
from html.parser import HTMLParser
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from mtg_gateway import searchpanel as sp
from mtg_gateway import settings_page
from mtg_gateway import social as social_mod
from mtg_gateway import sync as sync_mod
from mtg_gateway.config import MANAGED_SETTINGS
from mtg_gateway.scan import service as scan_service
from mtg_gateway.scan.scryfall import ScryfallClient
from mtg_gateway.ui import icon

from .conftest import Harness, Stack, StackOptions, stack_with
from .test_admin import NAVIGATE, admin_browser
from .test_android_offer import UAS
from .test_decks_and_proxy import call, linked_user, mcp_token, sse_json, structured
from .test_settings_page import gw as settings_gw
from .test_social_layout import linked, post
from .test_track_a_sync import _Decks, _sync

__all__ = ["settings_gw"]

SUB = "user-1"
CALLER: contextvars.ContextVar[str] = contextvars.ContextVar("kept_f12_caller", default="nobody")

stack_options = stack_with(StackOptions(settings={}, scryfall=True))


def _scryfall(stack: Stack, handler: Callable) -> Any:
    service = stack.gw.scan
    service.scryfall = ScryfallClient(
        "https://scryfall.test",
        min_interval=0.0,
        http=httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://scryfall.test"),
    )
    return service


async def test_a_stuck_lookup_is_deferred_when_the_call_budget_ends(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = stack.sf.handle
    never = asyncio.Event()

    async def stuck(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/cards/named":
            await never.wait()
        return real(request)

    service = _scryfall(stack, stuck)
    monkeypatch.setattr(service, "call_seconds", 0.05)
    token = await mcp_token(stack.h)
    async with asyncio.timeout(10):
        out = await call(stack.h, token, "resolve_cards", {"cards": [{"name": "Zxqv Blorth"}]})
    body = out["structuredContent"]
    assert [c["status"] for c in body["cards"]] == ["deferred"] and body["complete"] is False, body


async def test_only_one_read_of_the_picker_lists_runs_at_a_time(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = [1000.0]
    monkeypatch.setattr(scan_service, "time", SimpleNamespace(monotonic=lambda: now[0], time=lambda: now[0]))
    release = asyncio.Event()
    asked: list[str] = []
    real = stack.sf.handle

    async def held(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.path)
        await release.wait()
        return real(request)

    service = _scryfall(stack, held)
    async with asyncio.timeout(10):
        service.ensure_search_options()
        while not asked:
            await asyncio.sleep(0)
        now[0] += 3600.0
        service.ensure_search_options()
        release.set()
        await service.search_options()
    assert asked.count("/sets") == 1, asked


async def test_the_picker_lists_are_read_outside_the_members_request_context(stack: Stack) -> None:
    seen: list[str] = []
    real = stack.sf.handle

    def noting(request: httpx.Request) -> httpx.Response:
        seen.append(CALLER.get())
        return real(request)

    service = _scryfall(stack, noting)
    token = CALLER.set("a member's request")
    try:
        service.ensure_search_options()
        async with asyncio.timeout(10):
            await service.search_options()
    finally:
        CALLER.reset(token)
    assert seen and set(seen) == {"nobody"}, seen


async def test_amend_proposal_keeps_what_new_deck_is_while_its_fields_are_explained_elsewhere(
    stack: Stack,
) -> None:
    token = await mcp_token(stack.h)
    tools = sse_json(await stack.h.mcp(token, "tools/list", {}, rid=3))["result"]["tools"]
    new_deck = next(t for t in tools if t["name"] == "amend_proposal")["inputSchema"]["properties"][
        "new_deck"
    ]
    assert new_deck.get("description"), new_deck
    assert '"description"' not in json.dumps({k: v for k, v in new_deck.items() if k != "description"})


async def test_a_stored_change_list_comes_back_in_the_spelling_amend_takes(stack: Stack) -> None:
    token = await linked_user(stack)
    change = {"action": "add", "name": "Sol Ring", "finish": "foil"}
    plain = {"action": "add", "name": "Cultivate", "finish": "nonfoil"}
    made = structured(
        await call(stack.h, token, "propose_deck_changes", {"deck_id": "42", "changes": [change, plain]})
    )
    assert made["ok"], made
    read = structured(
        await call(stack.h, token, "proposal_status", {"proposal_id": made["proposal_id"], "full": True})
    )
    got = read["changes"]
    assert [(c.get("name"), c.get("finish")) for c in got] == [("Sol Ring", "foil"), ("Cultivate", "nonfoil")]
    assert not any("card_name" in c for c in got), got


def test_the_view_sheet_button_has_the_eye_and_a_filters_button_the_funnel() -> None:
    def button(word: str) -> str:
        row = sp.name_row(
            label="Name",
            name="q",
            value="",
            placeholder="",
            input_id="q",
            search_label="Search",
            filters_word=word,
        )
        return next(b for b in re.findall(r"<button.*?</button>", row) if "sp-open" in b)

    assert icon("eye") in button("View") and icon("filter") not in button("View")
    assert icon("filter") in button("Filters") and icon("eye") not in button("Filters")


class _Tags(HTMLParser):
    VOID = {"input", "br", "img", "wbr", "meta", "link", "use", "path"}

    def __init__(self, text: str) -> None:
        super().__init__()
        self.stack: list[tuple[str, dict[str, str | None]]] = []
        self.found: list[tuple[str, dict[str, str | None], list[tuple[str, dict[str, str | None]]]]] = []
        self.feed(text)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.found.append((tag, dict(attrs), list(self.stack)))
        if tag not in self.VOID:
            self.stack.append((tag, dict(attrs)))

    def handle_endtag(self, tag: str) -> None:
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                return


def test_the_link_to_the_other_search_is_a_plain_button_shaped_link_beside_the_one_submit() -> None:
    row = sp.name_row(
        label="Name",
        name="q",
        value="",
        placeholder="",
        input_id="q",
        search_label="Search",
        cross_html=sp.cross_link("Card search", "/cards", "search"),
        filters_button=False,
    )
    tags = _Tags(row).found
    ((tag, attrs, _),) = [t for t in tags if t[1].get("href") == "/cards"]
    assert tag == "a" and attrs.get("role") != "button"
    assert {c for c in (attrs.get("class") or "").split() if c.startswith("btn")} == {"btn", "btn-plain"}, (
        attrs
    )
    assert [t[1].get("type") for t in tags if t[0] == "button"] == ["submit"]


def test_every_plain_text_of_a_filter_group_is_escaped() -> None:
    bad = "<b>x</b>"
    out = sp.group(bad, "", hint=bad) + sp.colours_group(
        label=bad, name="c", chosen=(), mode_name="m", mode_options=[("a", bad)], mode_value="a", hint=bad
    )
    assert "<b>" not in out and out.count("&lt;b&gt;x&lt;/b&gt;") >= 5, out


def test_the_pick_list_opens_without_scripts() -> None:
    out = sp.pick_group(
        label="Rarity", name="r", options=[("r", "Rare"), ("m", "Mythic rare")], chosen=["r"], none_text="Any"
    )
    boxes = [t for t in _Tags(out).found if t[0] == "input"]
    assert len(boxes) == 2
    for _tag, _attrs, above in boxes:
        assert "details" in [t for t, _ in above], out
        assert not any("hidden" in a for _t, a in above), out
    assert "<summary" in out


def test_a_search_without_a_direction_shows_no_direction_control() -> None:
    def selects(**over: str) -> list[str | None]:
        out = sp.sort_group(order_name="order", orders=[("name", "Name")], order="name", order_id="o", **over)
        return [a.get("name") for t, a, _ in _Tags(out).found if t == "select"]

    assert selects(dir_name="dir") == ["order", "dir"]
    assert selects() == ["order"]


def _row(page: str, key: str) -> str:
    return page.split(f"id='s-row-{key}'", 1)[1].split("id='s-row-", 1)[0]


async def _settings(h: Harness) -> tuple[str, Any]:
    b = await admin_browser(h)
    r = await b.http.get("/admin/settings", headers=NAVIGATE)
    assert r.status_code == 200
    return r.text, b


async def test_a_setting_at_its_default_says_so_to_screen_readers_only(settings_gw: Harness) -> None:
    page, b = await _settings(settings_gw)
    await b.aclose()
    said = [a for _t, a, _ in _Tags(page).found if (a.get("id") or "").startswith("s-")]
    by_id = {a["id"]: a.get("class") or "" for a in said}
    assert by_id["s-forge_games"].split() == ["sr-only"], by_id["s-forge_games"]
    visible = re.findall(r"<(?!span class='sr-only')\w+[^>]*>Default\.<", page)
    assert visible == []
    assert "Set in your stack" in _row(page, "deck_sync_minutes")


class _Form(HTMLParser):
    def __init__(self, text: str) -> None:
        super().__init__()
        self.pairs: list[tuple[str, str, str]] = []
        self.feed(text)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        if tag == "input" and a.get("name") and "disabled" not in a:
            kind = a.get("type") or "text"
            if kind not in ("checkbox", "radio") or "checked" in a:
                self.pairs.append((a["name"] or "", a.get("value") or "", kind))


async def test_an_unticked_switch_still_sends_off_so_it_can_be_turned_off(settings_gw: Harness) -> None:
    page, b = await _settings(settings_gw)
    try:
        live = settings_gw.app.state.gateway.live
        key = next(
            k
            for k, s in MANAGED_SETTINGS.items()
            if s.kind == "bool" and k not in settings_page.CONFIRM and live.get(k) is True
        )
        form = next(f for f in re.findall(r"<form.*?</form>", page, re.S) if f"s-row-{key}" in f)
        sent: dict[str, str] = {}
        for name, value, kind in _Form(form).pairs:
            if name != f"v_{key}" or kind == "hidden":
                if kind != "submit":
                    sent.setdefault(name, value)
        sent["csrf"] = await b.csrf("/admin/settings")
        r = await b.http.post("/admin/settings", data=sent)
        assert r.status_code in (200, 303), r.text
        assert live.get(key) is False
    finally:
        await b.aclose()


async def test_approval_modes_are_radios_so_every_whole_name_shows(settings_gw: Harness) -> None:
    page, b = await _settings(settings_gw)
    await b.aclose()
    named = [s for s in MANAGED_SETTINGS.values() if s.kind == "choice" and s.labels]
    assert named
    for spec in named:
        row = _row(page, spec.key)
        assert "<select" not in row, spec.key
        labels = re.findall(
            r"<label class='mode-pick'><input type='radio'[^>]*><span>([^<]*)</span></label>", row
        )
        assert len(labels) == len(spec.choices) and all(labels), (spec.key, labels)


async def test_the_allowed_range_is_written_as_its_number_box_writes_numbers(settings_gw: Harness) -> None:
    page, b = await _settings(settings_gw)
    await b.aclose()
    boxes = [a for t, a, _ in _Tags(page).found if t == "input" and a.get("type") == "number"]
    assert any(float(a["max"] or 0) >= 1000 for a in boxes)
    for a in boxes:
        key = (a["id"] or "").removeprefix("f-")
        said = re.search(rf"id='r-{key}'>Allowed: ([^<]*)<", page)
        assert said and said[1].endswith(f"to\u00a0{float(a['max']):,.10g}"), (
            key,
            said and said[1],
            a["max"],
        )


@pytest.mark.parametrize("agent,shown", [("windows", False), ("iphone", False), ("android", True)])
async def test_only_a_browser_that_can_install_the_app_is_shown_its_steps(
    stack: Stack, agent: str, shown: bool
) -> None:
    headers = {"User-Agent": UAS[agent], "Sec-Fetch-Mode": "navigate", "Accept": "text/html"}
    b = await linked(stack)
    try:
        r = await b.http.get("/install?for=android", headers=headers)
    finally:
        await b.aclose()
    if shown:
        assert r.status_code == 200 and "Steps for" in r.text
    else:
        assert r.status_code == 303 and r.headers["location"] == "/install"


def _pages(stack: Stack, names: list[list[tuple[int, str]]], gates: dict[int, asyncio.Event]) -> list[int]:
    asked: list[int] = []
    real = stack.ark.handle

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path.endswith("/following/"):
            page = int(request.url.params.get("page", "1"))
            asked.append(page)
            if page in gates:
                await gates[page].wait()
            rows = [{"id": i, "username": n} for i, n in names[page - 1]]
            more = "more" if page < len(names) else None
            return httpx.Response(200, json={"next": more, "results": rows})
        return real(request)

    stack.ark.transport.handler = handler
    return asked


def _many(count: int) -> list[list[tuple[int, str]]]:
    return [[(1000 + n, f"friend{n}")] for n in range(1, count + 1)]


async def _until(ready: Callable[[], object]) -> None:
    async with asyncio.timeout(10):
        while not ready():
            await asyncio.sleep(0.005)


async def test_deck_pages_read_less_of_a_following_list_than_a_lookup_of_one_name(stack: Stack) -> None:
    await linked_user(stack)
    social = stack.gw.social
    asked = _pages(stack, _many(30), {})
    await social.following_names(SUB)
    shown = len(asked)
    assert await social.find_followed(SUB, "not-followed") is None
    assert 0 < shown < len(asked), (shown, asked)


async def test_a_following_read_under_way_during_a_follow_is_not_kept(stack: Stack) -> None:
    await linked_user(stack)
    social = stack.gw.social
    release = asyncio.Event()
    asked = _pages(stack, _many(1), {1: release})
    reading = asyncio.create_task(social.following_names(SUB))
    await _until(lambda: asked)
    async with asyncio.timeout(10):
        await social.follow(SUB, 78, True)
        release.set()
        await reading
        await social.following_names(SUB)
    assert asked == [1, 1], asked


async def test_parallel_lookups_of_one_member_never_read_a_page_twice(stack: Stack) -> None:
    await linked_user(stack)
    social = stack.gw.social
    release = asyncio.Event()
    asked = _pages(stack, _many(3), {1: release})
    first = asyncio.create_task(social.following_names(SUB))
    await _until(lambda: asked)
    second = asyncio.create_task(social.following_names(SUB))
    for _ in range(50):
        await asyncio.sleep(0)
    release.set()
    async with asyncio.timeout(10):
        one, two = await asyncio.gather(first, second)
    assert asked == [1, 2, 3] and one == two and len(one) == 3, asked


async def test_a_deck_pages_short_read_is_not_stuck_behind_a_long_lookup(stack: Stack) -> None:
    await linked_user(stack)
    social = stack.gw.social
    seventh, eighth = asyncio.Event(), asyncio.Event()
    asked = _pages(stack, _many(9), {7: seventh, 8: eighth})
    long = asyncio.create_task(social.find_followed(SUB, "not-followed"))
    await _until(lambda: 7 in asked)
    short = asyncio.create_task(social.following_names(SUB))
    for _ in range(50):
        await asyncio.sleep(0)
    seventh.set()
    try:
        done, _ = await asyncio.wait({short}, timeout=5)
        assert short in done and not long.done()
        assert len(short.result()) >= 6
    finally:
        eighth.set()
        async with asyncio.timeout(10):
            await asyncio.gather(long, short)


async def test_reading_further_on_never_keeps_a_following_list_past_its_time(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = [1000.0]
    monkeypatch.setattr(social_mod, "time", SimpleNamespace(monotonic=lambda: now[0]))
    await linked_user(stack)
    social = stack.gw.social
    asked = _pages(stack, _many(8), {})
    await social.following_names(SUB)
    now[0] += social_mod.FOLLOWING_TTL - 5
    assert await social.find_followed(SUB, "friend8") == (1008, "friend8")
    assert asked == [1, 2, 3, 4, 5, 6, 7, 8]
    now[0] += 10
    await social.following_names(SUB)
    assert asked[8:9] == [1], asked


async def test_adding_a_collaborator_does_not_read_the_deck_a_second_time(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    await linked_user(stack)
    decks = stack.gw.decks
    real = decks.get_own_deck
    reads: list[str] = []

    async def counted(sub: str, deck_id: str) -> Any:
        reads.append(deck_id)
        return await real(sub, deck_id)

    monkeypatch.setattr(decks, "get_own_deck", counted)
    out = await stack.gw.social.add_collaborator(SUB, "42", 78)
    assert out == {"added": True, "verified": True} and reads == ["42"], reads


def _comment(cid: int, points: int = 0, owner: str = "amy", uid: int = 78) -> dict[str, Any]:
    return {
        "id": cid,
        "text": f"Comment {cid}.",
        "owner": {"id": uid, "username": owner, "avatar": None, "frame": None},
        "parent": 300043,
        "originalPost": 300043,
        "createdAt": "2026-10-10T12:00:00Z",
        "editedAt": None,
        "points": points,
        "userInput": 0,
        "childrenCount": 0,
        "children": {"count": 0, "results": []},
        "archived": False,
        "locked": False,
        "type": 4,
    }


async def test_a_vote_just_after_the_thread_loaded_does_not_read_the_deck_again(stack: Stack) -> None:
    b = await linked(stack)
    try:
        stack.ark.private.discard(43)
        stack.ark.comments[300043] = [_comment(555001)]
        assert (await b.http.get("/social/api/decks/43/comments")).status_code == 200
        before = stack.ark.calls.count(("GET", "/api/decks/43/"))
        r = await post(b, "/social/api/decks/43/comments/555001/vote", {"vote": "up"})
        assert r.status_code == 200, r.text
        assert before >= 1 and stack.ark.calls.count(("GET", "/api/decks/43/")) == before
    finally:
        await b.aclose()


async def test_a_huge_comment_page_number_is_capped_before_archidekt_is_asked(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    await linked_user(stack)
    stack.ark.private.discard(43)
    real = stack.ark.handle
    pages: list[int] = []

    def noting(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/comments/300043/":
            pages.append(int(request.url.params["page"]))
        return real(request)

    monkeypatch.setattr(stack.ark.transport, "handler", noting)
    await stack.gw.social.comments(SUB, "43", 10**12)
    assert len(pages) == 1 and 1 < pages[0] <= 100_000, pages


@pytest.mark.parametrize("now_on,shown_on", [(2, 3), (2, 1)])
async def test_a_comment_that_a_vote_moved_to_the_next_page_over_is_still_found(
    stack: Stack, now_on: int, shown_on: int
) -> None:
    b = await linked(stack)
    try:
        stack.ark.private.discard(43)
        stack.ark.comment_page_size = 2
        stack.ark.comments[300043] = [_comment(555001 + n, points=20 - n) for n in range(6)]
        cid = 555001 + (now_on - 1) * 2
        r = await post(b, f"/social/api/decks/43/comments/{cid}/vote", {"vote": "up", "page": shown_on})
        assert r.status_code == 200, r.text
        assert stack.ark.votes[("alice", cid)] == 1
    finally:
        await b.aclose()


async def test_a_new_comment_is_marked_as_the_members_own_at_once(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = await linked(stack)
    try:
        stack.ark.private.discard(43)
        stack.ark.comments[300043] = []
        real = stack.ark.handle

        def nameless(request: httpx.Request) -> httpx.Response:
            answer = real(request)
            if request.url.path == "/api/comments/createComment/":
                made = json.loads(answer.content)
                made["owner"] = {}
                return httpx.Response(201, json=made)
            return answer

        monkeypatch.setattr(stack.ark.transport, "handler", nameless)
        r = await post(b, "/social/api/decks/43/comments", {"text": "Mine."})
        assert r.status_code == 201, r.text
        mine = (await b.http.get("/social/api/decks/43/comments")).json()["me"]
        assert mine and r.json()["comment"]["owner"]["id"] == mine
    finally:
        await b.aclose()


async def test_a_comment_is_posted_exactly_as_cleaning_it_once_showed_it(stack: Stack) -> None:
    b = await linked(stack)
    try:
        stack.ark.private.discard(43)
        stack.ark.comments[300043] = []
        hidden = "\x01" + json.dumps({"ops": [{"insert": "Try Cultivate."}]})
        shown = social_mod.comment_text(hidden)
        r = await post(b, "/social/api/decks/43/comments", {"text": shown})
        assert r.status_code == 201, r.text
        assert r.json()["comment"]["text"] == shown == "Try Cultivate."
    finally:
        await b.aclose()


async def test_no_second_deck_check_starts_while_one_is_under_way(monkeypatch: pytest.MonkeyPatch) -> None:
    now = [1000.0]
    monkeypatch.setattr(sync_mod, "time", SimpleNamespace(monotonic=lambda: now[0]))
    release = asyncio.Event()

    class Held(_Decks):
        async def sync_deck_list(self, sub: str) -> list[dict[str, str]] | None:
            out = await super().sync_deck_list(sub)
            await release.wait()
            return out

    decks = Held({"u": []}, {"u": {}})
    sync = _sync(decks)
    sync.opened("u")
    await _until(lambda: decks.calls)
    now[0] += sync_mod.OPEN_GAP + 1
    sync.opened("u")
    for _ in range(50):
        await asyncio.sleep(0)
    release.set()
    async with asyncio.timeout(10):
        await sync.check("u")
    assert decks.calls == [("list", "u")] * 2, decks.calls


async def test_a_member_with_no_link_is_looked_up_once_a_gap(monkeypatch: pytest.MonkeyPatch) -> None:
    decks = _Decks({}, {})
    looked: list[str] = []
    monkeypatch.setattr(decks.db, "get_link", lambda sub: looked.append(sub))
    sync = _sync(decks)
    for _ in range(3):
        sync.opened("u")
    assert looked == ["u"] and decks.calls == []


async def test_one_members_deck_check_waits_for_anothers_to_finish() -> None:
    release, second_started = asyncio.Event(), asyncio.Event()
    order: list[str] = []

    class Held(_Decks):
        async def sync_deck_list(self, sub: str) -> list[dict[str, str]] | None:
            out = await super().sync_deck_list(sub)
            order.append(f"{sub} starts")
            if sub == "a":
                await release.wait()
            else:
                second_started.set()
            order.append(f"{sub} ends")
            return out

    sync = _sync(Held({"a": [], "b": []}, {}))
    first = asyncio.create_task(sync.check("a"))
    await _until(lambda: order)
    second = asyncio.create_task(sync.check("b"))
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(second_started.wait(), 0.5)
    release.set()
    async with asyncio.timeout(10):
        await asyncio.gather(first, second)
    assert order == ["a starts", "a ends", "b starts", "b ends"], order


async def test_the_members_own_decks_are_checked_before_other_peoples() -> None:
    decks = _Decks({"u": ["99", "1"]}, {"u": {"1": "t1"}})
    await _sync(decks).check("u")
    assert [c for c in decks.calls if c[0].startswith("read")] == [("read", "1"), ("read_any", "99")]
