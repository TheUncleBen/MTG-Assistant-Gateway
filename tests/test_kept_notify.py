from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from typing import Any

import httpx
import pytest

from mtg_gateway import notify, packages
from mtg_gateway.membership import Membership

from .conftest import Stack
from .test_decks_and_proxy import Browser
from .test_notify_app import OPTIONS as NTFY
from .test_notify_app import Stream
from .test_notify_app import _member as _phone
from .test_packages import _c, _deck_with

NOTIFY_URL = "https://ntfy.test"


def _notifier(handler: Any) -> notify.Notifier:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return notify.Notifier(NOTIFY_URL, "secret-token", None, "https://mtg.test", http=http)


@pytest.mark.parametrize(
    "text",
    [
        "{{.title}}",
        "{{ range until 9 }}a{{ end }}",
        "a\r\nTemplate: yes",
        '"},"template":"yes"',
        "?template=yes",
    ],
)
async def test_a_members_text_stays_text_and_never_asks_ntfy_for_a_template(text: str) -> None:
    seen: list[httpx.Request] = []

    def keep(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={})

    assert await _notifier(keep).publish("mtg-topic", text, text, "/a", tags="report", group="a-1")
    [sent] = seen
    assert str(sent.url) == NOTIFY_URL + "/"
    asks = {"template", "tpl", "x-template", "x-tpl"}
    assert not asks & set(sent.headers) and "Template" not in str(sent.headers)
    body = json.loads(sent.content)
    assert set(body) == {"topic", "title", "message", "click", "tags", "sequence_id"}
    assert (body["title"], body["message"]) == (text, text)


@pytest.mark.parametrize("failure", [httpx.ReadTimeout, httpx.RemoteProtocolError])
async def test_a_publish_that_fails_on_the_wire_never_raises_to_its_caller(
    failure: type[httpx.HTTPError],
) -> None:
    def broken(request: httpx.Request) -> httpx.Response:
        raise failure("gone", request=request)

    notifier = _notifier(broken)
    try:
        sent: object = await notifier.publish("mtg-topic", "t", "m")
    except httpx.HTTPError as raised:
        sent = raised
    assert sent is False


async def test_a_refused_publish_logs_the_status_and_nothing_the_server_said(
    caplog: pytest.LogCaptureFixture,
) -> None:
    n = _notifier(lambda r: httpx.Response(403, text="secret-token is not allowed on mtg-topic"))
    with caplog.at_level(logging.DEBUG, "mtg_gateway"):
        assert await n.publish("mtg-topic", "t", "m") is False
    assert "403" in caplog.text
    assert "secret-token" not in caplog.text and "not allowed" not in caplog.text


@pytest.mark.parametrize("status", [400, 401, 403])
async def test_a_publish_the_server_refuses_is_not_sent_again(
    monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    monkeypatch.setattr(notify, "PUSH_RETRY_DELAYS", (0.01, 0.01))
    asked: list[int] = []

    def refuse(request: httpx.Request) -> httpx.Response:
        asked.append(1)
        return httpx.Response(status)

    n = _notifier(refuse)
    await n.publish("mtg-topic", "t", "m", retry=True)
    await asyncio.gather(*n._tasks)
    assert len(asked) == 1


async def test_the_gateway_stopping_gives_up_a_message_waiting_to_be_sent_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(notify, "PUSH_RETRY_DELAYS", (30.0,))
    n = _notifier(lambda r: httpx.Response(500))
    await n.publish("mtg-topic", "t", "m", retry=True)
    await asyncio.wait_for(n.drain(), 2)


def test_a_long_running_gateway_forgets_the_oldest_waiting_decks(monkeypatch: pytest.MonkeyPatch) -> None:
    n = _notifier(lambda r: httpx.Response(200))
    monkeypatch.setattr(n, "soon", lambda *a, **k: None)
    n._waiting.update({("u", f"deck-{i}"): 1 for i in range(5000)})
    n.deck_waiting("u", "9000", "Deck", 1, "/proposals")
    assert len(n._waiting) < 5000
    assert ("u", "deck-0") not in n._waiting
    assert ("u", "deck-4999") in n._waiting and ("u", "deck-9000") in n._waiting


async def test_changes_close_together_are_counted_once() -> None:
    counted: list[str] = []
    n = _notifier(lambda r: httpx.Response(200))
    n.recount_delay = 0.01

    def count(sub: str) -> dict:
        counted.append(sub)
        return {}

    n.watch_waiting(count)
    for _ in range(3):
        n.proposals_changed("u", None)
    await asyncio.sleep(0.05)
    await n.drain()
    assert counted == ["u"]


async def test_ending_the_app_connections_from_another_thread_wakes_the_gateway_at_once() -> None:
    n = _notifier(lambda r: httpx.Response(200))
    n.start()
    stopper = threading.Timer(0.05, n.close_streams)
    started = time.monotonic()
    stopper.start()
    await asyncio.wait_for(n._closing.wait(), 2)
    stopper.join()
    assert time.monotonic() - started < 1


async def test_the_http_client_made_for_one_stream_is_closed_with_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made: list[httpx.AsyncClient] = []

    class Made(httpx.AsyncClient):
        def __init__(self, **kw: Any) -> None:
            super().__init__(transport=httpx.MockTransport(lambda r: httpx.Response(200)), **kw)
            made.append(self)

    monkeypatch.setattr(notify.httpx, "AsyncClient", Made)
    n = notify.Notifier(NOTIFY_URL, "secret-token", None, "https://mtg.test")
    upstream = await n.open_upstream("mtg-topic", "")
    assert not made[0].is_closed
    await n.close_upstream(upstream)
    assert len(made) == 1 and made[0].is_closed


@pytest.mark.parametrize("stack_options", [NTFY])
async def test_connections_waiting_on_ntfy_are_already_counted_against_the_cap(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    b, key = await _phone(stack)
    gate = asyncio.Event()

    async def slow(topic: str, since: str) -> None:
        await gate.wait()

    monkeypatch.setattr(stack.gw.notifier, "open_upstream", slow)
    try:
        many = [Stream(stack, key) for _ in range(notify.STREAM_MAX_PER_KEY + 2)]
        await asyncio.sleep(0.1)
        gate.set()
        statuses = sorted([(await s.start()).status for s in many])
        assert statuses == [429, 429] + [503] * notify.STREAM_MAX_PER_KEY
        for s in many:
            await s.close()
    finally:
        await b.aclose()


@pytest.mark.parametrize("stack_options", [NTFY])
async def test_one_stream_ending_frees_its_own_connection_only_once(stack: Stack) -> None:
    b, key = await _phone(stack)
    try:
        first = await Stream(stack, key).start()
        second = await Stream(stack, key).start()
        stack.ntfy.feeds[-1].put_nowait(None)
        assert await second.ended()
        assert stack.gw.notifier.streams(key) == 1
        await first.close()
    finally:
        await b.aclose()


@pytest.mark.parametrize("stack_options", [NTFY])
async def test_a_stream_of_a_member_removed_at_the_provider_is_cut_off_at_the_next_check(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(notify, "STREAM_KEEPALIVE", 0.05)
    monkeypatch.setattr(notify, "STREAM_RECHECK", 0.1)
    b, key = await _phone(stack)
    try:
        s = await Stream(stack, key).start()

        async def removed(sub: str) -> Membership:
            return Membership.REVOKED

        monkeypatch.setattr(stack.gw.membership, "check", removed)
        assert await asyncio.wait_for(s.ended(), 2)
    finally:
        await b.aclose()


def test_a_format_nobody_knows_is_a_difference_and_never_stops_the_check() -> None:
    said = packages.differences(
        {"intendedFormats": ["Kitchen Table"]},
        {"keywords": "", "budget": None, "intendedFormats": [3]},
    )
    assert len(said) == 1 and "Kitchen Table" in said[0]


@pytest.mark.parametrize("zone", ["Maybeboard", "Sideboard"])
def test_a_packages_own_maybeboard_and_sideboard_are_not_added(zone: str) -> None:
    pkg = _deck_with([_c("Opt"), _c("Shock", 1, [zone])], deck_id="2", block={"id": 9})
    pkg.categories.append({"name": "Maybeboard", "includedInDeck": False, "isPremier": False})
    _, changes, _ = packages.adds(_deck_with([]), pkg)
    assert [c["card_name"] for c in changes] == ["Opt"]


@pytest.mark.parametrize("path,field,value", [("/theme", "theme", "dark"), ("/layout", "layout", "desktop")])
async def test_the_pages_script_can_read_the_look_cookies_to_check_a_page_back_restored(
    stack: Stack, path: str, field: str, value: str
) -> None:
    b = Browser(stack.h)
    await b.login("/account")
    try:
        data = {"csrf": await b.csrf("/account"), field: value}
        r = await b.http.post(path, data=data, headers={"Accept": "application/json"})
        cookie = r.headers["set-cookie"]
        assert f"={value}" in cookie and "httponly" not in cookie.lower()
    finally:
        await b.aclose()
