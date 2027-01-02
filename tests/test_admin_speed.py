from __future__ import annotations

import time

from mtg_gateway import timing
from mtg_gateway.admin import _speed_card
from mtg_gateway.timing import PageTime, SpeedLog

from .conftest import Harness
from .test_admin import NAVIGATE, admin_browser, gw  # noqa: F401


def _log(now: float) -> SpeedLog:
    log = SpeedLog()
    log.started = now - 3 * 86400
    log.add(PageTime(now - 2 * 86400, "/forum", 30.0, 30.0, 29.0, 0, 200))
    for _ in range(19):
        log.add(PageTime(now - 60, "/users/{username}", 0.4, 0.3, 0.0, 0, 200))
    log.add(PageTime(now - 30, "/users/{username}", 17.3, 17.0, 16.5, 0, 200))
    log.add(PageTime(now - 20, "/decks/{deck_id}", 9.0, 8.8, 0.2, 0, 200))
    log.add(PageTime(now - 10, "/collection", 2.0, 1.0, 0.1, 2, 429))
    return log


def test_the_summary_keeps_a_day_and_finds_the_slow_pages() -> None:
    now = time.time()
    d = _log(now).summary(now)
    assert d["views"] == 22 and d["slow"] == 2
    routes = {r["route"]: r for r in d["routes"]}
    assert "/forum" not in routes
    assert routes["/users/{username}"]["views"] == 20 and routes["/users/{username}"]["max"] == 17.3
    assert [r["route"] for r in d["routes"]][:2] == ["/users/{username}", "/decks/{deck_id}"]
    assert d["failures"] == 2


def _unbroken(html: str) -> str:
    return html.replace("<wbr>", "")


def test_the_card_says_why_each_slow_page_was_slow() -> None:
    now = time.time()
    card = _speed_card(_log(now).summary(now))
    assert "<h2 id='speed-h'>Speed, last 24\u00a0h</h2>" in card
    assert "22 views, 2 slower than 3\u00a0s" in card
    assert "/users/{username}" not in _unbroken(card) and "Member page" in card
    assert "waiting for a turn with Archidekt" in card
    assert (
        "/decks/{deck_id}" not in _unbroken(card) and "The largest part: Archidekt answering slowly" in card
    )
    assert "Archidekt failed or asked to slow down 2 times" in card
    assert "a restart starts it again" in card
    empty = _speed_card(SpeedLog().summary())
    assert "No page views yet." in empty


async def test_the_overview_shows_it_with_page_patterns_only(gw: Harness, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setattr(timing, "speed_log", SpeedLog())
    from mtg_gateway import admin

    log = SpeedLog()
    monkeypatch.setattr(admin, "speed_log", log)
    b = await admin_browser(gw)
    try:
        log.add(PageTime(time.time(), "/users/{username}", 5.0, 4.9, 4.0, 0, 200))
        r = await b.http.get("/admin", headers=NAVIGATE)
        assert r.status_code == 200 and "Speed, last 24\u00a0h" in r.text
        assert "Member page" in r.text and "/users/{username}" not in _unbroken(r.text)
        assert "shared with the same read under way" in r.text
    finally:
        await b.aclose()


async def test_every_page_view_is_counted_by_its_pattern(gw: Harness, monkeypatch) -> None:  # noqa: F811
    log = SpeedLog()
    monkeypatch.setattr(timing, "speed_log", log)
    b = await admin_browser(gw)
    try:
        await b.http.get("/admin/users", headers=NAVIGATE)
        await b.http.get("/static/feedback.js")
        routes = [r.route for r in log.rows()]
        assert "/admin/users" in routes and not any(r.startswith("/static") for r in routes)
    finally:
        await b.aclose()


def test_the_card_shows_the_identity_providers_share() -> None:
    now = time.time()
    log = SpeedLog()
    log.add(PageTime(now - 5, "/decks/{deck_id}/settings", 2.0, 0.1, 0.0, 0, 200, 1.6))
    log.add(PageTime(now - 4, "/decks/{deck_id}/settings", 0.2, 0.1, 0.0, 0, 200, 0.0))
    d = log.summary(now)
    assert abs(d["idp"] - 1.6) < 1e-9
    assert abs(d["routes"][0]["idp"] - 0.8) < 1e-9
    card = _speed_card(d)
    assert "Identity provider" in card and "1.6\u00a0s asking whether members may still come in" in card
    assert "Identity provider: 0.8\u00a0s on average" in card
    assert "The largest part: asking the identity provider" in card


async def test_a_page_views_identity_provider_time_is_logged(monkeypatch) -> None:
    from starlette.responses import PlainTextResponse

    log = SpeedLog()
    monkeypatch.setattr(timing, "speed_log", log)

    async def page(scope, receive, send) -> None:
        timing.add_time(timing.idp_time, 0.25)
        await PlainTextResponse("ok")(scope, receive, send)

    app = timing.TimingMiddleware(page)
    sent: list = []

    async def receive() -> dict:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict) -> None:
        sent.append(message)

    await app({"type": "http", "method": "GET", "path": "/decks", "headers": []}, receive, send)
    assert [round(r.idp, 2) for r in log.rows()] == [0.25]
