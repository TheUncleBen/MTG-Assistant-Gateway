from __future__ import annotations

import calendar
import html
import json
import re
import time
from pathlib import Path

import pytest

from mtg_gateway import history_view, ui
from mtg_gateway.db import Database

from .conftest import Stack, stack_with
from .test_companion import COMPANION, NAV, linked_browser
from .test_decks_and_proxy import call, mcp_token, structured

stack_options = stack_with(COMPANION)

FIX = Path(__file__).parent / "fixtures" / "reports"
GOLDFISH = (FIX / "goldfish_run.md").read_text()
GOLDFISH_PRECON = (FIX / "goldfish_run_precon.md").read_text()
VALIDATION = (FIX / "validation_issues.md").read_text()
DAY = 86400


class _FrozenTime:
    def __init__(self, now: int) -> None:
        self._now = now

    def time(self) -> float:
        return float(self._now)

    def __getattr__(self, name: str) -> object:
        return getattr(time, name)


def page_clock(monkeypatch: pytest.MonkeyPatch) -> int:
    real = int(time.time())
    now = real if real % DAY >= 8 * 3600 + 600 else real - real % DAY - 1
    monkeypatch.setattr(history_view, "time", _FrozenTime(now))
    return now


def seed_history(db: Database, sub: str, *, now: int) -> None:
    link = db.get_link(sub)
    uid = (link or {}).get("archidekt_user_id")
    owner = {"owner": {"id": int(uid), "username": link["archidekt_username"]}} if link and uid else {}
    for i in range(60):
        deck = "42" if i % 2 == 0 else "43"
        pid = f"p{i:02d}"
        state = ("applied", "pending", "rejected", "failed")[i % 4]
        db.save_proposal(
            {
                "id": pid,
                "owner_sub": sub,
                "kind": "restore" if i == 4 else "edit",
                "deck_id": deck,
                "deck_name": "Liesa Test Deck" if deck == "42" else "Reap the Tides",
                "baseline_fingerprint": "f",
                "changes": [],
                "diff_text": f"+1 Sol Ring\n-1 Card {i}" if i % 2 == 0 else f"+1 Counterspell\n-1 Card {i}",
                "expires_at": now + 3600,
                "created_by_client": "__browser__" if i % 3 == 0 else "app-1",
            }
        )
        if state != "pending":
            db.finish_proposal(pid, state=state, result={})
        with db.tx() as c:
            c.execute("UPDATE proposals SET created_at = ? WHERE id = ?", (now - i * (DAY // 3) - 60, pid))
        if state == "applied":
            db.save_snapshot(
                f"s{i:02d}",
                owner_sub=sub,
                deck_id=deck,
                proposal_id=pid,
                fingerprint="f",
                deck={
                    "id": deck,
                    "name": "Liesa Test Deck" if deck == "42" else "Reap the Tides",
                    "cards": [],
                    **owner,
                },
            )
            with db.tx() as c:
                c.execute(
                    "UPDATE snapshots SET taken_at = ? WHERE id = ?", (now - i * (DAY // 3) - 30, f"s{i:02d}")
                )


def store_report(
    db: Database,
    sub: str,
    rid: str,
    *,
    deck_id: str = "42",
    deck_name: str = "Liesa Test Deck",
    taken_at: int | None = None,
    stats: dict | None = None,
    goldfish: str | None = GOLDFISH,
) -> None:
    with db.tx() as c:
        c.execute(
            "INSERT INTO reports (id, owner_sub, deck_id, deck_name, fingerprint, taken_at, stats_json, "
            "goldfish_json, validation_json, created_by_client) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                rid,
                sub,
                deck_id,
                deck_name,
                "fp",
                taken_at or int(time.time()) - 300,
                json.dumps(
                    {
                        "card_count": 100,
                        "land_count": 34,
                        "average_mana_value": 3.2,
                        "price_total": 310.0,
                        "mana_curve": {"0": 0, "1": 9, "2": 17, "3": 19, "4": 6, "5": 8, "6": 3, "7+": 4},
                        "colour_pips": {"W": 35, "B": 41},
                        "mana_sources": {"W": 23, "B": 26},
                        "commanders": ["Liesa, Forgotten Archangel"],
                        **(stats or {}),
                    }
                ),
                json.dumps({"tool": "goldfish_run", "ok": True, "text": goldfish}) if goldfish else None,
                json.dumps({"tool": "validate_decklist", "ok": True, "text": VALIDATION}),
                "__browser__",
            ),
        )


def test_db_lists_narrow_in_sql(tmp_path: Path) -> None:
    db = Database(tmp_path / "h.sqlite")
    db.upsert_user("u", email="u@example.test", name="U", preferred_username="u", groups=[])
    now = int(time.time())
    seed_history(db, "u", now=now)
    assert len(db.list_proposals("u")) == 20
    mine = db.list_proposals("u", limit=100, deck_id="42")
    assert len(mine) == 30 and {p["deck_id"] for p in mine} == {"42"}
    assert [p["id"] for p in mine][:3] == ["p00", "p02", "p04"]
    assert [p["id"] for p in db.list_proposals("u", limit=5, deck_id="42", offset=5)] == [
        f"p{i:02d}" for i in (10, 12, 14, 16, 18)
    ]
    assert [p["id"] for p in db.list_proposals("u", limit=100, kinds=["restore"])] == ["p04"]
    applied = db.list_proposals("u", limit=100, deck_id="42", states=["applied"])
    assert len(applied) == 15 and all(p["state"] == "applied" for p in applied)
    with db.tx() as c:
        c.execute("UPDATE proposals SET expires_at = ? WHERE id = 'p01'", (now - 5,))
    assert [p["id"] for p in db.list_proposals("u", limit=100, states=["expired"])] == ["p01"]
    pending = db.list_proposals("u", limit=100, states=["pending"])
    assert "p01" not in {p["id"] for p in pending} and "p05" in {p["id"] for p in pending}
    assert {p["deck_id"] for p in db.list_proposals("u", limit=100, search="counterspell")} == {"43"}
    assert {p["deck_id"] for p in db.list_proposals("u", limit=100, search="reap the")} == {"43"}
    assert db.list_proposals("u", limit=100, search="100%_") == []
    snaps = db.list_snapshots("u", limit=100, deck_id="42")
    assert len(snaps) == 15 and {x["deck_id"] for x in snaps} == {"42"}
    assert len(db.list_snapshots("u", limit=100, search="liesa")) == 15
    assert db.list_snapshots("u", limit=100, search="Reap") == []
    assert len(db.list_snapshots("u", limit=4, deck_id="42", offset=13)) == 2
    assert db.history_decks("u") == {"42": "Liesa Test Deck", "43": "Reap the Tides"}
    recent = db.list_proposals("u", limit=100, since=now - 2 * DAY)
    assert {p["id"] for p in recent} == {f"p{i:02d}" for i in range(6)}
    assert [p["id"] for p in db.list_proposals("u", limit=100, since=now - DAY, until=now - 3600)] == [
        "p01",
        "p02",
    ]
    assert db.list_proposals("u", limit=100, since=now - 59) == []
    assert db.list_proposals("u", limit=100, since=now - 60) == db.list_proposals("u", limit=1)
    assert {x["snapshot_id"] for x in db.list_snapshots("u", limit=100, since=now - 2 * DAY)} == {
        "s00",
        "s04",
    }
    assert db.list_snapshots("u", limit=100, since=now - 2 * DAY, until=now - DAY) == [
        db.list_snapshots("u", limit=100)[1]
    ]


def _table(body: str) -> str:
    return body.split("class='ui-table hy-table ui-rows'")[1].split("<div class='loadmore'")[0]


def _entries(body: str) -> list[str]:
    rows = re.split(r"(?=<div class='tr)", _table(body))
    return [r for r in rows if r.startswith("<div class='tr'>") or r.startswith("<div class='tr' data-deck")]


def _ids(body: str) -> set[str]:
    table = _table(body)
    return (
        set(re.findall(r"open=s-(\w+)'", table))
        | set(re.findall(r"open=p-(\w+)'", table))
        | set(re.findall(r"/history/reports/(rep_\w+)'", table))
    )


@pytest.mark.parametrize(
    "diff,summary,said",
    [
        ("+1 Sol Ring\n-1 Island", "+1 Sol Ring; -1 Island", "Add 1 Sol Ring; Remove 1 Island"),
        (
            "+1 A\n-1 B\n+2 C\n+1 D",
            "+1 A; -1 B; +2 C (+1 more)",
            "Add 1 A; Remove 1 B; Add 2 C (+1 more)",
        ),
        (
            "Description: changed: “+1/+1 counters; -1 life each turn”",
            "Description: changed: “+1/+1 counters; -1 life each turn”",
            "Description: changed: “+1/+1 counters; -1 life each turn”",
        ),
        (
            "Name: Alpha; +1 beta\n+1 Sol Ring",
            "Name: Alpha; +1 beta; +1 Sol Ring",
            "Name: Alpha; +1 beta; Add 1 Sol Ring",
        ),
        ("+1 Sol Ring\n-1 Island", "+1 Sol Ring; -1 Isl", "Add 1 Sol Ring; Remove 1 Isl"),
        ("", "+1 Sol Ring; -1 Island", "Add 1 Sol Ring; Remove 1 Island"),
        ("+1 Sol Ring", "A tidy mana base", "A tidy mana base"),
        ("Name: a; +1 b and more", "Name: a; +1 b", "Name: a; +1 b"),
    ],
)
def test_history_words_only_the_changes_themselves(diff: str, summary: str, said: str) -> None:
    row = {"id": "p1", "kind": "edit", "summary": summary, "diff_text": diff}
    line = html.unescape(history_view._change_event(row)["line"]).replace("\u00a0", " ")
    assert line.endswith(f": {said}"), line
    session = [{"diff_text": diff}, {"diff_text": "+1 Zed"}]
    if len(diff.splitlines()) == 1:
        both = html.unescape(history_view._change_event({**row, "session": session})["line"])
        assert both.replace("\u00a0", " ").startswith("2 edits on the deck page: ")
        assert ("Remove 1 life" in both.replace("\u00a0", " ")) is False


async def test_history_page_filters_groups_and_pages(stack: Stack, monkeypatch: pytest.MonkeyPatch) -> None:
    b = await linked_browser(stack)
    try:
        gw = stack.h.app.state.gateway
        sub = gw.db._one("SELECT sub FROM users", ())["sub"]
        now = page_clock(monkeypatch)
        seed_history(gw.db, sub, now=now)
        for i in range(20):
            gw.db.save_snapshot(
                f"x{i:02d}",
                owner_sub=sub,
                deck_id="42",
                proposal_id=None,
                fingerprint="f",
                deck={"id": "42", "name": "Liesa Test Deck", "cards": []},
            )
            with gw.db.tx() as c:
                c.execute("UPDATE snapshots SET taken_at = ? WHERE id = ?", (now - 30 * DAY - i, f"x{i:02d}"))
        store_report(gw.db, sub, "rep_a", taken_at=now - 100)
        store_report(gw.db, sub, "rep_b", taken_at=now - 2 * DAY)
        page = await b.http.get("/history?deck_id=42", headers=NAV)
        assert page.status_code == 200
        body = page.text.split("<main")[1]
        rows = _entries(body)
        assert len(rows) == 25
        assert "Rejected" not in body and "/proposals/p02'" not in body and "/proposals/p06'" not in body
        changes = [r for r in rows if "open=p-p08'" in r]
        assert (
            changes
            and ">Change</span>" in changes[0]
            and "Add\u00a01\u00a0Sol Ring; Remove\u00a01\u00a0Card 8" in changes[0]
        )
        assert "Load more</a>" in body and "25 of 52</p>" in body
        assert "<div class='tr daygroup'>Today\u00a0·\u00a0" in body
        assert "<div class='tr daygroup'>Yesterday\u00a0·\u00a0" in body
        snaps = [r for r in rows if "open=s-" in r and "open=p-" not in r]
        assert snaps and all("Restore (review first)" in r and ">Details</span>" in r for r in snaps)
        assert all("class='sm-only chev'" in r and "class='kebab'" in r for r in rows)
        tests = [r for r in rows if "/history/reports/rep_a'" in r]
        assert (
            tests
            and ">Test</span>" in tests[0]
            and "<a class='btn' href='/history/reports/rep_a' aria-label='Open'>" in tests[0]
        )
        assert "<span class='sr-only'>Snapshots do not record who made them</span>" in snaps[0]
        assert "—" not in snaps[0]
        assert "Everything <span class='n'>52</span>" in body and "Tests <span class='n'>2</span>" in body
        assert "Changes <span class='n'>15</span>" in body and "Snapshots <span class='n'>35</span>" in body
        assert "placeholder='Deck name'" in body and body.count("<select") == 3
        assert "<option value='42' selected>Sample Commander Deck</option>" in body
        assert "Liesa Test Deck</option>" not in body
        assert (
            "<optgroup label='No longer on Archidekt'><option value='43'>Reap the Tides</option></optgroup>"
            in body
        )
        assert "<select name='when' aria-label='When'>" in body
        assert "<option value='day' data-row='Day' selected>Group by day</option>" in body
        older = (await b.http.get("/history?deck_id=42&offset=25", headers=NAV)).text.split("<main")[1]
        assert "50 of 52</p>" in older
        last = (await b.http.get("/history?deck_id=42&offset=50", headers=NAV)).text.split("<main")[1]
        assert not _ids(body) & _ids(older) and len(_ids(body) | _ids(older) | _ids(last)) == 52
        reps = (await b.http.get("/history?type=tests", headers=NAV)).text.split("<main")[1]
        assert _ids(reps) == {"rep_a", "rep_b"}
        assert _ids((await b.http.get("/history?type=reports", headers=NAV)).text.split("<main")[1]) == {
            "rep_a",
            "rep_b",
        }
        restores = (await b.http.get("/history?type=restores", headers=NAV)).text.split("<main")[1]
        assert _ids(restores) == {f"p{i:02d}" for i in range(0, 60, 4)}
        found = (await b.http.get("/history?q=reap", headers=NAV)).text.split("<main")[1]
        assert "value='reap'" in found and "Nothing matches these filters" in found
        nothing = await b.http.get("/history?q=zzzz-nothing", headers=NAV)
        assert "Nothing matches these filters" in nothing.text
        odd = await b.http.get("/history?type=bogus&offset=abc&when=never&group=colour", headers=NAV)
        assert odd.status_code == 200
        obody = odd.text.split("<main")[1]
        assert "<option value='' selected>Any time</option>" in obody
        assert "<option value='day' data-row='Day' selected>Group by day</option>" in obody
        links = obody.split("<nav class='ui-chips'")[1]
        assert "when=" not in links and "group=" not in links
    finally:
        await b.aclose()


async def test_history_when_presets(stack: Stack, monkeypatch: pytest.MonkeyPatch) -> None:
    b = await linked_browser(stack)
    try:
        gw = stack.h.app.state.gateway
        sub = gw.db._one("SELECT sub FROM users", ())["sub"]
        now = calendar.timegm((2026, 6, 15, 14, 0, 0))
        monkeypatch.setattr(history_view, "time", _FrozenTime(now))
        midnight = now - now % DAY
        jan1 = int(calendar.timegm((time.gmtime(now).tm_year, 1, 1, 0, 0, 0)))

        def snapshot(sid: str, at: int, deck: str = "42") -> None:
            gw.db.save_snapshot(
                sid,
                owner_sub=sub,
                deck_id=deck,
                proposal_id=None,
                fingerprint="f",
                deck={
                    "id": deck,
                    "name": "Liesa Test Deck" if deck == "42" else "Reap the Tides",
                    "cards": [],
                },
            )
            with gw.db.tx() as c:
                c.execute("UPDATE snapshots SET taken_at = ? WHERE id = ?", (at, sid))

        snapshot("s_now", now - 5)
        snapshot("s_midnight", midnight)
        snapshot("s_yesterday", midnight - 1, deck="43")
        snapshot("s_6d", midnight - 6 * DAY)
        snapshot("s_7d", midnight - 7 * DAY - 1)
        snapshot("s_29d", midnight - 29 * DAY)
        snapshot("s_89d", midnight - 89 * DAY)
        snapshot("s_100d", midnight - 100 * DAY)
        snapshot("s_jan1", jan1)
        snapshot("s_lastyear", jan1 - 1)
        store_report(gw.db, sub, "rep_old", taken_at=midnight - 10 * DAY)
        store_report(gw.db, sub, "rep_new", taken_at=now - 50)

        async def ids(query: str) -> set[str]:
            page = await b.http.get(f"/history{query}", headers=NAV)
            assert page.status_code == 200
            body = page.text.split("<main")[1]
            return _ids(body) if "class='ui-table hy-table ui-rows'" in body else set()

        everything = {
            "s_now", "s_midnight", "s_yesterday", "s_6d", "s_7d", "s_29d", "s_89d", "s_100d",
            "s_jan1", "s_lastyear", "rep_old", "rep_new",
        }  # fmt: skip
        assert await ids("") == everything
        assert await ids("?when=today") == {"s_now", "s_midnight", "rep_new"}
        assert await ids("?when=7d") == {"s_now", "s_midnight", "s_yesterday", "s_6d", "rep_new"}
        assert await ids("?when=30d") == {
            "s_now",
            "s_midnight",
            "s_yesterday",
            "s_6d",
            "s_7d",
            "s_29d",
            "rep_old",
            "rep_new",
        }
        assert "s_100d" not in await ids("?when=90d") and "s_89d" in await ids("?when=90d")
        year = await ids("?when=year")
        assert "s_jan1" in year and "s_lastyear" not in year
        assert await ids("?when=sometime") == everything
        assert await ids("?when=7d&deck_id=43") == {"s_yesterday"}
        assert await ids("?when=7d&type=reports") == {"rep_new"}
        body = (await b.http.get("/history?when=7d&type=snapshots", headers=NAV)).text.split("<main")[1]
        assert "<option value='7d' selected>Last 7 days</option>" in body
        for i in range(30):
            snapshot(f"s_fill{i}", now - 100 - i)
        pbody = (await b.http.get("/history?when=today", headers=NAV)).text.split("<main")[1]
        assert "href='/history?when=today&amp;offset=25' rel='next' data-load-more" in pbody
        obody = (await b.http.get("/history?when=today&offset=25", headers=NAV)).text.split("<main")[1]
        assert "s_yesterday" not in obody
    finally:
        await b.aclose()


async def test_history_grouped_by_deck(stack: Stack) -> None:
    b = await linked_browser(stack)
    try:
        gw = stack.h.app.state.gateway
        sub = gw.db._one("SELECT sub FROM users", ())["sub"]
        now = int(time.time())
        seed_history(gw.db, sub, now=now)
        store_report(gw.db, sub, "rep_a", deck_id="43", deck_name="Reap the Tides", taken_at=now - 10)
        page = await b.http.get("/history?group=deck", headers=NAV)
        assert page.status_code == 200
        body = page.text.split("<main")[1]
        listing = _table(body)
        assert "<option value='deck' data-row='Deck' selected>Group by deck</option>" in body
        heads = re.findall(
            r"<div class='tr group hy-group nochk'><span class='m'><a href='/decks/(\d+)'>([^<]+)</a>",
            listing,
        )
        assert heads == [("42", "Liesa Test Deck"), ("43", "Reap the Tides")]
        assert "<a class='ui-cap' href='/history?deck_id=43&amp;group=deck'>Only this deck</a>" in listing
        assert "open=p-p" in listing.split("<div class='tr' data-deck")[1]
        assert len(_entries(body)) == 25 and "daygroup" not in listing
        sec42, sec43 = listing.split("<div class='tr group hy-group nochk'>")[1:]
        assert "/history/reports/rep_a'" in sec43 and "open=s-" not in sec43
        s42 = list(dict.fromkeys(re.findall(r"open=s-(s\d\d)'", sec42)))
        assert s42 == sorted(s42) and len(s42) == 9
        assert "Restore (review first)" in sec42 and "open=p-p04'" in sec42
        own = (await b.http.get("/history?group=deck&deck_id=42&type=snapshots", headers=NAV)).text
        own_body = own.split("<main")[1]
        assert _table(own_body).count("hy-group") == 1 and "only this deck" not in own_body
        nothing = await b.http.get("/history?group=deck&q=zzzz-nothing", headers=NAV)
        assert "Nothing matches these filters" in nothing.text
    finally:
        await b.aclose()


async def test_report_page_and_exports(stack: Stack) -> None:
    b = await linked_browser(stack)
    try:
        gw = stack.h.app.state.gateway
        sub = gw.db._one("SELECT sub FROM users", ())["sub"]
        store_report(gw.db, sub, "rep_real")
        page = await b.http.get("/history/reports/rep_real?reused=1", headers=NAV)
        assert page.status_code == 200
        body = page.text.split("<main")[1]
        for text in (
            "<h1>Deck test report</h1><p class='ui-sub rv-deck'>Liesa Test Deck</p>",
            "<span class='k'>Commander</span> Liesa, Forgotten Archangel",
            "<span class='k'>Solo test games</span> 300, through turn 10 (seed 42)",
            "<a class='ui-cap ui-back' href='/reports'>",
            "Played with their effect",
            "report is shown instead of testing it again",
            "class='tiles wide rv-stats'",
            "class='ci'",
            "class='charts rv-charts'",
            "<polyline class='s1'",
            "<rect class='col'",
            "What the quick solo test leaves out",
            "32 of the 98 cards in the test\u00a0(33%)",
            "Validation</h2><span class='ui-lbl orange'>",
            "2<small>issues found</small>",
            "Deck statistics",
            "class='bars'",
            "Raw output</summary>",
            "<a href='/history/reports/rep_real/export.md' download>",
            "<a href='/history/reports/rep_real/export.html' download>",
            "<button type='button' data-copy-from='rep-md'",
            "<textarea id='rep-md'",
        ):
            assert text in body, text
        assert "goldfish_" not in body and "run_deck_report" not in body
        assert "/static/export.js" in page.text
        md = await b.http.get("/history/reports/rep_real/export.md")
        assert md.status_code == 200 and md.headers["content-type"].startswith("text/markdown")
        assert md.headers["content-disposition"].startswith('attachment; filename="Liesa_Test_Deck-report-')
        assert md.text.startswith("# Deck report: Liesa Test Deck") and "## Metrics" not in md.text
        assert "https://mtg.test/history/reports/rep_real" in md.text
        assert re.search(r'-report-\d{4}-\d{2}-\d{2}\.md"$', md.headers["content-disposition"])
        assert "<time" not in md.text
        assert md.headers["cache-control"] == "no-store"
        doc = await b.http.get("/history/reports/rep_real/export.html")
        assert doc.status_code == 200 and doc.headers["content-type"].startswith("text/html")
        assert doc.headers["content-disposition"].endswith('.html"')
        assert doc.text.startswith("<!doctype html>") and "<script" not in doc.text and "<svg" in doc.text
        assert (
            "href='/decks" not in doc.text
            and ".tiles{" in doc.text
            and "@media (prefers-color-scheme" in doc.text
        )
        assert "script-src" not in doc.headers["content-security-policy"]
        assert (await b.http.get("/history/reports/rep_nope", headers=NAV)).status_code == 404
        assert (await b.http.get("/history/reports/rep_nope/export.md")).status_code == 404
        anon = await stack.h.http.get("/history/reports/rep_real/export.html")
        assert anon.status_code == 302 and anon.headers["location"].startswith("/login")
        deck = await b.http.get("/decks/42", headers=NAV)
        assert "data-busy-label='Testing…'" in deck.text and "The report opens at once" in deck.text
        assert "run_deck_report" not in deck.text
    finally:
        await b.aclose()


async def test_report_trends_on_a_decks_history(stack: Stack) -> None:
    h = stack.h
    b = await linked_browser(stack)
    try:
        token = await mcp_token(h)
        gw = h.app.state.gateway
        sub = gw.db._one("SELECT sub FROM users", ())["sub"]
        now = int(time.time())
        first_day = ui.day_text(time.strftime("%Y-%m-%d", time.gmtime(now - 9 * DAY)))
        last_day = ui.day_text(time.strftime("%Y-%m-%d", time.gmtime(now - DAY)))
        store_report(gw.db, sub, "rep_t1", taken_at=now - 9 * DAY)
        store_report(
            gw.db, sub, "rep_t2", taken_at=now - 5 * DAY, stats={"price_total": 305.5}, goldfish=None
        )
        store_report(
            gw.db,
            sub,
            "rep_t3",
            taken_at=now - DAY,
            stats={"average_mana_value": 3.0, "price_total": 290.25, "land_count": 36},
            goldfish=GOLDFISH_PRECON,
        )
        store_report(gw.db, sub, "rep_other", deck_id="43", deck_name="Reap the Tides")

        out = structured(await call(h, token, "list_deck_reports", {"deck_id": "42"}))
        trend = out["trend"]
        assert out["ok"] and trend["reports"] == 3 and trend["deck_id"] == "42"
        assert [p["report_id"] for p in trend["series"]] == ["rep_t1", "rep_t2", "rep_t3"]
        by_key = {m["key"]: m for m in trend["metrics"]}
        assert list(by_key) == [
            "average_mana_value",
            "land_count",
            "price_total",
            "commander_cast_median_turn",
            "kill_median_turn",
            "kill_pct",
        ]
        mv = by_key["average_mana_value"]
        assert (mv["first"], mv["latest"], mv["change"], mv["reports"]) == (3.2, 3.0, -0.2, 3)
        assert mv["first_at"] == now - 9 * DAY and mv["latest_at"] == now - DAY
        assert by_key["price_total"]["change"] == -19.75
        cast = by_key["commander_cast_median_turn"]
        assert (cast["first"], cast["latest"], cast["change"], cast["reports"]) == (5, 6, 1, 2)
        assert (by_key["kill_pct"]["first"], by_key["kill_pct"]["latest"]) == (57.0, 62.7)
        assert trend["series"][1]["kill_pct"] is None and trend["series"][2]["until_turn"] == 10
        assert structured(await call(h, token, "list_deck_reports", {"deck_id": "43"}))["trend"] is None
        assert "trend" not in structured(await call(h, token, "list_deck_reports", {}))

        page = await b.http.get("/history?deck_id=42", headers=NAV)
        body = page.text.split("<main")[1]
        assert page.status_code == 200 and "<h2 id='trend-h'>Report trends</h2>" in body
        assert body.count("<svg class='tspark'") == 6 and body.count("role='img'") >= 6
        assert (
            f"aria-label='Average mana value over 3 reports: 3.2 on {first_day}, 3 on {last_day}, down 0.2.'"
        ) in body
        assert "<b>$290.25</b>" in body and "Down $19.75 since $310.00 on" in body
        assert "<b>turn 6</b>" in body and "Up 1 turn since turn 5 on" in body
        assert "Up 5.7 percentage points since 57% on" in body
        table = body.split("<table>")[1].split("</table>")[0]
        assert table.index("rep_t1") < table.index("rep_t2") < table.index("rep_t3")
        assert "<td>–</td>" in table and "<th scope='col'>Turns played</th>" in table
        assert "Report trends" not in (await b.http.get("/history?deck_id=43", headers=NAV)).text
        assert "Report trends" not in (await b.http.get("/history", headers=NAV)).text
    finally:
        await b.aclose()


async def test_trends_never_mix_simulations_run_differently(stack: Stack) -> None:
    h = stack.h
    b = await linked_browser(stack)
    try:
        token = await mcp_token(h)
        gw = h.app.state.gateway
        sub = gw.db._one("SELECT sub FROM users", ())["sub"]
        now = int(time.time())
        store_report(gw.db, sub, "rep_c1", taken_at=now - 9 * DAY)
        sixty = {"_run": {"mode": "constructed", "games": 300}}
        store_report(gw.db, sub, "rep_s1", taken_at=now - 5 * DAY, stats=sixty, goldfish=GOLDFISH_PRECON)
        store_report(gw.db, sub, "rep_s2", taken_at=now - DAY, stats=sixty)

        out = structured(await call(h, token, "list_deck_reports", {"deck_id": "42"}))
        trend = out["trend"]
        assert [p["settings"]["mode"] for p in trend["series"]] == ["commander", "constructed", "constructed"]
        assert (
            trend["series"][0]["settings"]["games"] == 300
            and "goldfish" in trend["series"][0]["settings"]["engines"]
        )
        assert trend["settings_changes"] == [
            {
                "report_id": "rep_s1",
                "taken_at": now - 5 * DAY,
                "changed": {"mode": ["commander", "constructed"]},
            }
        ]
        by_key = {m["key"]: m for m in trend["metrics"]}
        kill = by_key["kill_pct"]
        assert kill["reports"] == 2 and kill["left_out"] == 1 and kill["since_report_id"] == "rep_s1"
        assert (kill["first"], kill["latest"]) == (62.7, 57.0)
        assert "left_out" not in by_key["average_mana_value"]
        listed = out["reports"][0]
        assert listed["status"] == "complete" and listed["engine_label"] == "Without the rules engine"
        assert listed["settings"]["mode"] == "constructed"
        got = structured(await call(h, token, "get_deck_report", {"report_id": "rep_s2"}))
        assert "_run" not in got["stats"] and got["settings"]["mode"] == "constructed"

        page = await b.http.get("/history?deck_id=42", headers=NAV)
        body = page.text.split("<main")[1]
        assert "The run settings changed between these reports" in body
        assert "1 earlier report ran with other settings (game or turns) and is left out." in body
        table = body.split("<table>")[1].split("</table>")[0]
        assert "<th scope='col'>Settings</th>" in table
        assert "Commander · 300 games · to turn 10" in table and "60-card · 300 games" in table
        assert "without the rules engine" in table
    finally:
        await b.aclose()


async def test_a_relinked_member_keeps_the_old_accounts_history(stack: Stack) -> None:
    b = await linked_browser(stack)
    try:
        gw = stack.h.app.state.gateway
        sub = gw.db._one("SELECT sub FROM users", ())["sub"]
        link = gw.db.get_link(sub)
        me = {"id": int(link["archidekt_user_id"]), "username": link["archidekt_username"]}
        before = {"id": 999999, "username": "my-old-account"}
        now = int(time.time())

        def snapshot(sid: str, deck: str, name: str, owner: dict) -> None:
            gw.db.save_snapshot(
                sid,
                owner_sub=sub,
                deck_id=deck,
                proposal_id=None,
                fingerprint="f",
                deck={"id": deck, "name": name, "cards": [], "owner": owner},
            )
            with gw.db.tx() as c:
                c.execute("UPDATE snapshots SET taken_at = ? WHERE id = ?", (now - DAY, sid))

        snapshot("s_old_account", "7001", "Old Account Deck", before)
        snapshot("s_mine_gone", "7002", "Mine Deleted", me)
        gw.db.save_proposal(
            {
                "id": "p_old_account",
                "owner_sub": sub,
                "kind": "edit",
                "deck_id": "7003",
                "deck_name": "Old Account Other",
                "baseline_fingerprint": "f",
                "changes": [],
                "diff_text": "+1 Sol Ring",
                "expires_at": now + 3600,
            }
        )
        gw.db.audit("archidekt_linked", sub=sub, detail={"archidekt_username": before["username"]})
        with gw.db.tx() as c:
            c.execute("UPDATE proposals SET created_at = ? WHERE id = 'p_old_account'", (now - 30 * DAY,))
            c.execute("UPDATE archidekt_links SET created_at = ? WHERE sub = ?", (now - 2 * DAY, sub))
            c.execute(
                "UPDATE audit_log SET at = ? WHERE sub = ? AND event = 'archidekt_linked' "
                "AND detail_json LIKE '%my-old-account%'",
                (now - 60 * DAY, sub),
            )
        page = await b.http.get("/history", headers=NAV)
        body = page.text.split("<main")[1]
        gone = body.split("<optgroup label='No longer on Archidekt'>")[1].split("</optgroup>")[0]
        assert "Mine Deleted" in gone
        assert "Old Account Deck" not in gone and "Old Account Other" not in gone
        assert "<option value='7001'>Old Account Deck</option>" in body
        assert "<option value='7003'>Old Account Other</option>" in body
        snaps = [r for r in _entries(body) if "open=s-" in r]
        (old_row,) = [r for r in snaps if "Old Account Deck" in r]
        (mine_row,) = [r for r in snaps if "Mine Deleted" in r]
        assert "action='/history/restore'" in old_row and "Deleted on Archidekt" not in old_row
        assert "action='/history/restore'" not in mine_row and "Deleted on Archidekt" in mine_row
    finally:
        await b.aclose()


def test_own_decks_are_the_linked_accounts_only(tmp_path: Path) -> None:
    db = Database(tmp_path / "g.db")
    db.upsert_user("u", email=None, name=None, preferred_username=None, groups=[])
    now = int(time.time())

    def at(sql: str, when: int, key: str) -> None:
        with db.tx() as c:
            c.execute(sql, (when, key))

    def proposal(pid: str, deck: str, when: int) -> None:
        db.save_proposal(
            {
                "id": pid,
                "owner_sub": "u",
                "kind": "edit",
                "deck_id": deck,
                "deck_name": deck,
                "baseline_fingerprint": "f",
                "changes": [],
                "diff_text": "x",
                "expires_at": now + 3600,
            }
        )
        at("UPDATE proposals SET created_at = ? WHERE id = ?", when, pid)

    def linked(name: str, when: int) -> None:
        db.audit("archidekt_linked", sub="u", detail={"archidekt_username": name})
        at("UPDATE audit_log SET at = ? WHERE id = (SELECT MAX(id) FROM audit_log WHERE ? != '')", when, "x")

    def own(**kw) -> set[str]:
        return db.own_history_deck_ids("u", **{"account_id": "7", "username": "Me", "linked_at": now, **kw})

    for sid, deck, owner in (("s1", "1", {"id": 7}), ("s2", "2", {"id": 8}), ("s3", "3", None)):
        db.save_snapshot(
            sid, owner_sub="u", deck_id=deck, proposal_id=None, fingerprint="f", deck={"owner": owner}
        )
        at("UPDATE snapshots SET taken_at = ? WHERE id = ?", now - 50 * DAY, sid)
    proposal("p_now", "10", now + 1)
    proposal("p_before", "11", now - 40 * DAY)
    assert own() == {"1", "3", "10", "11"}
    linked("me", now - 60 * DAY)
    linked("Me", now)
    assert own() == {"1", "3", "10", "11"}
    linked("someone-else", now - 45 * DAY)
    assert own() == {"1", "3", "10"}
    assert own(username="") == {"1", "10"}


def test_deck_filter_groups_use_live_names_and_set_gone_decks_apart() -> None:
    from mtg_gateway.history_view import deck_filter_groups

    seen = {"42": "Old name", "43": "Deleted deck", "new": "Brand new", "collection": "x", "44": "Kept"}
    live = [{"id": "42", "name": "New name"}, {"id": "44", "name": ""}]
    own = {"42", "43", "44"}
    current, gone = deck_filter_groups(seen, live, listed={"42", "44"}, own=own)
    assert current == {"42": "New name", "collection": "Your binder", "44": "Kept"}
    assert gone == {"43": "Deleted deck"}
    current, gone = deck_filter_groups(seen, live, listed=None, own=own)
    assert gone == {} and current["43"] == "Deleted deck"
    current, gone = deck_filter_groups(seen, None, listed=None, own=own)
    assert gone == {} and current["42"] == "Old name"


def test_only_a_deck_known_as_the_members_can_be_no_longer_on_archidekt() -> None:
    from mtg_gateway.history_view import deck_filter_groups

    seen = {"42": "Mine", "43": "Mine, deleted", "900": "Someone else's"}
    live = [{"id": "42", "name": "Mine"}]
    current, gone = deck_filter_groups(seen, live, listed={"42"}, own={"42", "43"})
    assert gone == {"43": "Mine, deleted"}
    assert current == {"42": "Mine", "900": "Someone else's"}


def test_the_gone_group_follows_the_complete_list_not_a_later_read() -> None:
    from mtg_gateway.history_view import deck_filter_groups

    current, gone = deck_filter_groups({"42": "Mine"}, [], listed={"42"}, own={"42"})
    assert gone == {} and current == {"42": "Mine"}
