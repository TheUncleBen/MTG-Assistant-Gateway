"""The Proposals and History screens of the 2026-10 UI standard (P1, P2, P3, H1): a closed
proposal's risk is stored when it closes (with a one-time backfill), the waiting dashboard with
its widgets, chips, filters and selection bar, the All view paged newest first, one proposal as
a side panel or its own page, and History without proposals."""

from __future__ import annotations

import re
import time
from pathlib import Path

from mtg_gateway.db import Database
from mtg_gateway.modes import UNJUDGED

from .conftest import Stack, stack_with
from .test_companion import COMPANION, NAV, linked_browser
from .test_history_page import seed_history, store_report

stack_options = stack_with(COMPANION)

LOW_ROWS = [{"kind": "add", "name": "Sol Ring", "qty": 1, "before": 0, "after": 1}]


def _db(tmp_path: Path) -> Database:
    db = Database(tmp_path / "r.sqlite")
    db.upsert_user("u", email="u@example.test", name="U", preferred_username="u", groups=[])
    return db


def _save(db: Database, pid: str, *, rows: list | None = None, deck: str = "42", **extra: object) -> None:
    db.save_proposal(
        {
            "id": pid,
            "owner_sub": "u",
            "kind": "edit",
            "deck_id": deck,
            "deck_name": "Liesa Test Deck",
            "baseline_fingerprint": "f",
            "changes": [],
            "diff_text": "+1 Sol Ring",
            "expires_at": int(time.time()) + 3600,
            "created_by_client": "__browser__",
            **({"rows": rows} if rows is not None else {}),
            **extra,
        }
    )


def _risk(db: Database, pid: str) -> str | None:
    return db._one("SELECT risk FROM proposals WHERE id = ?", (pid,))["risk"]


# -- the stored risk ---------------------------------------------------------------
def test_risk_is_stored_when_a_proposal_closes_and_cleared_when_it_reopens(tmp_path: Path) -> None:
    db = _db(tmp_path)
    db.risk_source = lambda row: "low" if row.get("rows") else "high"
    _save(db, "a", rows=LOW_ROWS)
    _save(db, "b")
    assert _risk(db, "a") is None  # a waiting one is worked out on every read
    db.finish_proposal("a", state="applied", result={})
    db.close_proposal("b", "u", "withdrawn")
    assert _risk(db, "a") == "low" and _risk(db, "b") == "high"
    # once stored it no longer follows the settings
    db.risk_source = lambda row: "destructive"
    db.settle_risks()
    assert _risk(db, "a") == "low"
    # a reopened proposal waits again, so its risk is worked out on read once more
    assert db.reopen_proposal("b", "u")
    assert _risk(db, "b") is None


def test_backfill_stores_the_risk_of_closed_proposals_once(tmp_path: Path) -> None:
    db = _db(tmp_path)
    _save(db, "a", rows=LOW_ROWS)
    _save(db, "b")
    _save(db, "c")
    db.finish_proposal("a", state="applied", result={})  # no risk_source yet: as before the upgrade
    db.finish_proposal("b", state="failed", result={})
    assert _risk(db, "a") is None and _risk(db, "b") is None

    def odd(row: dict) -> str:
        if row["id"] == "b":
            raise ValueError("cannot judge")
        return "low"

    db.risk_source = odd
    assert db.settle_risks() == 1  # one odd row does not stop the rest
    # the odd row keeps the sentinel, so no later scan judges it (and logs) again
    assert _risk(db, "a") == "low" and _risk(db, "b") == UNJUDGED and _risk(db, "c") is None
    asked: list[str] = []

    def counting(row: dict) -> str:
        asked.append(row["id"])
        return "low"

    db.risk_source = counting
    assert db.settle_risks() == 0 and asked == []
    db.risk_source = lambda row: "odd"  # no tier at all: the same sentinel
    db.close_proposal("c", "u", "withdrawn")
    assert _risk(db, "c") == UNJUDGED


def test_the_closers_settle_only_the_rows_they_closed(tmp_path: Path) -> None:
    """purge_expired and fail_interrupted_applies judge the proposals they closed just now, never
    every closed row with no tier (that is the one-time backfill, DeckService at startup)."""
    db = _db(tmp_path)
    _save(db, "a", rows=LOW_ROWS)
    _save(db, "b", rows=LOW_ROWS)
    _save(db, "c", rows=LOW_ROWS)
    db.finish_proposal("a", state="applied", result={})  # closed before the upgrade: no tier
    asked: list[str] = []

    def counting(row: dict) -> str:
        asked.append(row["id"])
        return "low"

    db.risk_source = counting
    with db.tx() as c:
        c.execute("UPDATE proposals SET expires_at = ? WHERE id = 'b'", (int(time.time()) - 10,))
        c.execute("UPDATE proposals SET state = 'applying' WHERE id = 'c'")
    db.purge_expired()
    assert asked == ["b"] and _risk(db, "b") == "low" and _risk(db, "a") is None
    assert db.fail_interrupted_applies() == 1
    assert asked == ["b", "c"] and _risk(db, "c") == "low" and _risk(db, "a") is None
    db.purge_expired()
    assert asked == ["b", "c"]  # a tick with nothing closed judges nothing
    assert db.settle_risks() == 1 and asked == ["b", "c", "a"]  # the backfill takes the rest


async def test_a_stored_tier_keeps_its_own_reason_and_an_unjudged_one_is_a_dash(stack: Stack) -> None:
    """A closed proposal shows the tier stored when it closed with the reason it was judged by
    then, never one worked out under today's settings (which may contradict it), nor a generic
    "judged when it closed" (AT-12). One with nothing to judge it by (no review rows) shows a
    dash, not High, and the Risk filter never counts it as High."""
    b = await linked_browser(stack)
    try:
        gw = stack.h.app.state.gateway
        sub = gw.db._one("SELECT sub FROM users", ())["sub"]
        two = LOW_ROWS + [{"kind": "add", "name": "Arcane Signet", "qty": 1, "before": 0, "after": 1}]
        for pid, rows in (("lo", two), ("nr", None)):
            gw.db.save_proposal(
                {
                    "id": pid,
                    "owner_sub": sub,
                    "kind": "edit",
                    "deck_id": "42",
                    "deck_name": "Liesa Test Deck",
                    "baseline_fingerprint": "f",
                    "changes": [],
                    "diff_text": "+1 Sol Ring",
                    "expires_at": int(time.time()) + 3600,
                    "created_by_client": "__browser__",
                    **({"rows": rows} if rows is not None else {}),
                }
            )
            gw.db.finish_proposal(pid, state="applied", result={})
        assert _risk(gw.db, "lo") == "low" and _risk(gw.db, "nr") == UNJUDGED
        then = gw.decks.proposal_risk(sub, gw.db.get_proposal("lo", sub))[1]
        assert then and "judged" not in then
        gw.live.set("auto_apply_max_rows", 1, by="admin-1")  # today it would read High
        now = gw.decks.proposal_risk(sub, gw.db.get_proposal("lo", sub))
        assert now[0] == "high" and now[1] != then
        shown = gw.decks.describe(sub, "lo")
        assert (shown["risk"], shown["risk_reason"]) == ("low", then)
        assert "_risk_reason" not in (shown["result"] or {})  # kept for this, not shown as a result
        review = (await b.http.get("/proposals/lo", headers=NAV)).text
        assert f"Low: {then}" in review.replace("&#x27;", "'"), then
        unjudged = gw.decks.describe(sub, "nr")
        assert unjudged["risk"] is None and unjudged["risk_reason"] == ""
        body = (await b.http.get("/proposals?show=all", headers=NAV)).text.split("<main")[1]
        rows = {m[0]: m[1] for m in re.findall(r"href='/proposals/(lo|nr)\?show=all'(.*?)</div>", body)}
        assert "Low</span>" in rows["lo"] and "High" not in rows["lo"]
        assert "Risk not judged" in rows["nr"] and "High" not in rows["nr"]
        high = (await b.http.get("/proposals?show=all&risk=high", headers=NAV)).text.split("<main")[1]
        assert "/proposals/nr?" not in high and "/proposals/lo?" not in high
        low = (await b.http.get("/proposals?show=all&risk=low", headers=NAV)).text.split("<main")[1]
        assert "/proposals/lo?" in low and "/proposals/nr?" not in low
        page = (await b.http.get("/proposals/nr", headers=NAV)).text.split("<aside")[1]
        # the review page shows no risk label at all, not a lone dash (independent review of 0.7.46)
        assert "Risk not judged" not in page and "ui-none" not in page and "High" not in page
    finally:
        await b.aclose()


async def test_a_risk_nobody_can_judge_is_a_dash_while_waiting_too(stack: Stack) -> None:
    """A waiting edit with no review rows, and a closed one whose tier was never stored, show a
    dash rather than High (nothing judged them); the waiting one still waits for the member's own
    press, as a high-risk one does."""
    b = await linked_browser(stack)
    try:
        gw = stack.h.app.state.gateway
        sub = gw.db._one("SELECT sub FROM users", ())["sub"]
        for pid in ("wait", "shut"):
            gw.db.save_proposal(
                {
                    "id": pid,
                    "owner_sub": sub,
                    "kind": "edit",
                    "deck_id": "42",
                    "deck_name": "Liesa Test Deck",
                    "baseline_fingerprint": "f",
                    "changes": [],
                    "diff_text": "+1 Sol Ring",
                    "expires_at": int(time.time()) + 3600,
                    "created_by_client": "__browser__",
                }
            )
        gw.db._conn.execute("UPDATE proposals SET state = 'rejected' WHERE id = 'shut'")  # risk left NULL
        waiting = gw.decks.describe(sub, "wait")
        assert waiting["risk"] is None and waiting["risk_reason"] == ""
        assert waiting["assistant_may_apply"] is False
        assert gw.decks.describe(sub, "shut")["risk"] is None
        body = (await b.http.get("/proposals?show=all", headers=NAV)).text.split("<main")[1]
        rows = {m[0]: m[1] for m in re.findall(r"href='/proposals/(wait|shut)\?show=all'(.*?)</div>", body)}
        for pid in ("wait", "shut"):
            assert "Risk not judged" in rows[pid] and "High" not in rows[pid], pid
        page = (await b.http.get("/proposals/wait", headers=NAV)).text.split("<aside")[1]
        # the review page shows no risk label at all, not a lone dash (independent review of 0.7.46)
        assert "Risk not judged" not in page and "ui-none" not in page and "High" not in page
        # another app changed it after it was made: that is a reason, and it stays High
        gw.db._conn.execute(
            "UPDATE proposals SET version = 2, amended_by_client = 'other-app' WHERE id = 'wait'"
        )
        changed = gw.decks.describe(sub, "wait")
        assert changed["risk"] == "high" and "another app" in changed["risk_reason"]
        body = (await b.http.get("/proposals?show=all", headers=NAV)).text.split("<main")[1]
        rows = {m[0]: m[1] for m in re.findall(r"href='/proposals/(wait)\?show=all'(.*?)</div>", body)}
        assert "High" in rows["wait"] and "Risk not judged" not in rows["wait"]
    finally:
        await b.aclose()


def test_proposal_index_and_history_counts(tmp_path: Path) -> None:
    db = _db(tmp_path)
    now = int(time.time())
    seed_history(db, "u", now=now)
    index = db.proposal_index("u")
    assert len(index) == 60 and index[0]["id"] == "p00"  # every one, newest first
    assert {"risk", "board_no", "snapshot_id", "result"} <= set(index[0])
    counts = db.history_counts("u", deck_id=None, search="", since=None)
    assert counts["snapshots"] == 15 and counts["restores"] == 1  # p04, an applied restore
    # the search counts as the rows match: a restore by its deck's name or its change summary
    for q in ("liesa", "sol ring", "card 4", "reap"):
        rows = db.list_proposals("u", limit=100, kinds=["restore"], states=["applied"], search=q)
        assert db.history_counts("u", search=q)["restores"] == len(rows), q
    assert db.history_counts("u", search="sol ring")["restores"] == 1
    assert db.history_counts("u", search="sol ring")["snapshots"] == 0  # a snapshot has no summary
    assert db.history_counts("u", deck_id="43", search="", since=None)["snapshots"] == 0
    stats = db.snapshot_stats("u")
    assert stats["count"] == 15 and stats["decks"] == 1


# -- P1, P2, P3 --------------------------------------------------------------------
async def test_waiting_dashboard(stack: Stack) -> None:
    b = await linked_browser(stack)
    try:
        gw = stack.h.app.state.gateway
        sub = gw.db._one("SELECT sub FROM users", ())["sub"]
        seed_history(gw.db, sub, now=int(time.time()))
        r = await b.http.get("/proposals", headers=NAV)
        body = r.text.split("<main")[1]
        # (a number keeps to its unit with a no-break space, Q4)
        for lab in ("Waiting for you", "Needs a look", "Only you can apply", "Last 7\u00a0days"):
            assert re.search(rf"<span class='lab'>(<svg.*?</svg>)?<span class='t'>{lab}</span></span>", body)
        # the apps the waiting ones came from are a line of the Waiting widget (the fifth widget,
        # Waiting by app, went in the 0.7.46 redesign)
        assert (
            "Waiting by app" not in body
            and "10 from an unnamed assistant, 5 from you" in body
            and "from An assistant" not in body
        )
        assert "Undo last apply" not in body or "action='/proposals/undo'" in body
        # chips with counts; the filters, "The administrator" among From
        assert (
            "<a class='ui-chip' href='/proposals' aria-current='true'>Waiting <span class='n'>15</span>"
            in body
        )
        assert "All <span class='n'>60</span>" in body
        assert "placeholder='Search'" in body
        assert "<option value='admin'>The administrator</option>" in body
        assert (
            "<select name='risk' aria-label='Risk'>" in body
            and "<select name='when' aria-label='When'>" in body
        )
        # a grouped table with tick boxes and the selection bar
        assert "class='tr group'" in body and "id='deck-43'" in body
        assert body.count("name='pick'") == 15
        assert "class='ui-bar" in body and "data-long" in body
        assert "(deck 4" not in body
        # the deck filter narrows the table
        one = (await b.http.get("/proposals?deck_id=42", headers=NAV)).text.split("<main")[1]
        assert one.count("name='pick'") == 0
    finally:
        await b.aclose()


async def test_check_all_low_risk_only_ticks_rows(stack: Stack) -> None:
    b = await linked_browser(stack)
    try:
        gw = stack.h.app.state.gateway
        sub = gw.db._one("SELECT sub FROM users", ())["sub"]
        for pid, rows in (("lo", LOW_ROWS), ("hi", None)):
            gw.db.save_proposal(
                {
                    "id": pid,
                    "owner_sub": sub,
                    "kind": "edit",
                    "deck_id": "42",
                    "deck_name": "Sample Commander Deck",
                    "baseline_fingerprint": "f",
                    "changes": [],
                    "diff_text": "+1 Sol Ring",
                    "expires_at": int(time.time()) + 3600,
                    "created_by_client": "__browser__",
                    **({"rows": rows} if rows else {}),
                }
            )
        page = (await b.http.get("/proposals", headers=NAV)).text
        assert "Check all low-risk (1)" in page and "check=low" in page
        ticked = (await b.http.get("/proposals?check=low", headers=NAV)).text
        boxes = {
            m[0]: " checked" in m[1]
            for m in re.findall(r"<input type='checkbox' id='pk-(\w+)'([^>]*)>", ticked)
        }
        assert boxes == {"lo": True, "hi": False}
        assert gw.db.get_proposal("lo", sub)["state"] == "pending"  # nothing applied
    finally:
        await b.aclose()


async def test_all_view_pages_newest_first(stack: Stack) -> None:
    b = await linked_browser(stack)
    try:
        gw = stack.h.app.state.gateway
        sub = gw.db._one("SELECT sub FROM users", ())["sub"]
        seed_history(gw.db, sub, now=int(time.time()))
        body = (await b.http.get("/proposals?show=all", headers=NAV)).text.split("<main")[1]
        waiting = "<a class='tlink' href='/proposals'>Waiting</a>"
        assert f"To apply or reject several at once, open {waiting}." in body
        assert "name='pick'" not in body  # no tick boxes on All
        # each row links its proposal from its title, its Review and its ⋮
        ids = list(dict.fromkeys(re.findall(r"href='/proposals/(p\d\d)\?show=all'", body)))
        assert ids[:3] == ["p00", "p01", "p02"] and len(ids) == 25
        assert "25 of 60</p>" in body and "offset=25" in body and "Earlier" not in body
        older = (await b.http.get("/proposals?show=all&offset=25", headers=NAV)).text
        assert "50 of 60</p>" in older and "/proposals/p25?show=all" in older
        assert re.search(r"<span class='ui-lbl grey'>(<svg.*?</svg>)?Rejected</span>", body)
        # a failed one says why; the seeded ones store no error, so Archidekt did not refuse them
        assert "Could not be applied · <a class='ui-cap' href='/proposals/p03'>Why</a>" in body
        assert "Archidekt refused it" not in body
        assert "(deck 4" not in body
    finally:
        await b.aclose()


async def test_one_proposal_is_a_side_panel_or_a_page(stack: Stack) -> None:
    b = await linked_browser(stack)
    try:
        gw = stack.h.app.state.gateway
        sub = gw.db._one("SELECT sub FROM users", ())["sub"]
        seed_history(gw.db, sub, now=int(time.time()))
        gw.db.finish_proposal("p00", state="applied", result={"snapshot_id": "s00", "ok": True})
        panel = (await b.http.get("/proposals/p01", headers=NAV)).text.split("<main")[1]
        # the list stays beside the panel, which a narrow screen shows as the page itself
        assert "class='ui-split with-panel'" in panel and "<aside class='ui-drawer'" in panel
        assert (
            "<span>Proposals</span>" in panel and "href='/proposals/p01?full=1'>Open as a full page" in panel
        )
        assert "name='pick'" in panel.split("<aside")[0]
        assert "(deck 4" not in panel
        assert "14 other changes also wait on this deck." in panel and "Review all 15" in panel
        full = (await b.http.get("/proposals/p01?full=1", headers=NAV)).text.split("<main")[1]
        assert "class='pr-full'" in full and "name='pick'" not in full
        # a closed one: back to All, no expiry, its result data folded under Technical details
        closed = (await b.http.get("/proposals/p00", headers=NAV)).text.split("<main")[1]
        assert "<a class='ui-cap ui-back' href='/proposals?show=all'>" in closed
        assert "<dt>Expires</dt>" not in closed
        assert "<summary class='fold-btn'>Technical details</summary>" in closed
    finally:
        await b.aclose()


def test_a_failed_row_says_refused_only_when_archidekt_refused() -> None:
    """Archidekt's own no (a 4xx, a contract it did not keep) reads "Archidekt refused it"; the
    gateway restarting, a network error or a timeout and the backup copy read "Could not be
    applied", each with the Why link to the proposal."""
    from mtg_gateway.proposals_view import _closing_html

    def line(error: str | None) -> str:
        it = {
            "id": "f1",
            "state": "failed",
            "result": {"error": error} if error else {},
            "app": None,
            "applied_at": 0,
            "status_at": 0,
            "created_at": 0,
            "expires_at": 0,
        }
        return _closing_html(it, csrf=None, replaced_by=None, now=0.0)

    why = "<a class='ui-cap' href='/proposals/f1'>Why</a>"
    for refused in ("forbidden", "not_found", "auth", "rate_limited", "contract"):
        assert line(refused) == f"Archidekt refused it · {why}", refused
    # taken, but the check after it found something else than asked
    assert line("verify_mismatch") == f"Archidekt saved it differently · {why}"
    for other in ("interrupted", "unavailable", "internal", "backup_failed", None):
        assert line(other) == f"Could not be applied · {why}", other


# -- H1 ------------------------------------------------------------------------------
async def test_history_has_no_proposals(stack: Stack) -> None:
    b = await linked_browser(stack)
    try:
        gw = stack.h.app.state.gateway
        sub = gw.db._one("SELECT sub FROM users", ())["sub"]
        now = int(time.time())
        seed_history(gw.db, sub, now=now)
        store_report(gw.db, sub, "rep_a", taken_at=now - 100)
        store_report(gw.db, sub, "rep_z", deck_id="99", deck_name="", taken_at=now - 10)
        body = (await b.http.get("/history", headers=NAV)).text.split("<main")[1]
        assert "placeholder='Deck name'" in body
        # the Reports widget: the newest report's stored name, never its deck id; "All reports"
        assert "Latest: an unnamed deck, just now" in body and ">All reports</a>" in body
        assert "Deck 99" not in body and "Open Reports" not in body
        # the timeline (owner decision C7): 15 snapshots, 15 applied changes (1 a restore), 2 tests
        assert "Everything <span class='n'>32</span>" in body
        assert "Snapshots <span class='n'>15</span>" in body and "Changes <span class='n'>15</span>" in body
        # no waiting, rejected or failed proposal is listed (deck 43's are never applied); a snapshot
        # links the change it was taken before
        assert "+1 Counterspell" not in body and "Rejected" not in body
        snaps = (await b.http.get("/history?type=snapshots", headers=NAV)).text.split("<main")[1]
        rows = snaps.count("action='/history/restore'")
        assert rows == 15 and snaps.count("href='/history?type=snapshots&amp;open=s-") >= 30
        # no bare dash for the unrecorded "who" (polish C2): a screen reader hears why
        none = "<span class='ui-when'><span class='sr-only'>Snapshots do not record who made them</span>"
        assert none in body
        assert ">—<" not in body
        assert "Snapshots kept</span>" in body and "Backup copies</span>" in body
        details = (await b.http.get("/history?open=s-s00", headers=NAV)).text.split("<main")[1]
        drawer = details.split("<aside class='ui-drawer'")[1]
        assert "<span>History</span>" in drawer and "Restore (review first)" in drawer
        assert "<dd><span class='muted'>Not recorded</span></dd>" in drawer and "<dd>—</dd>" not in drawer
        # the back link is a grey capsule, not bare blue text (style only: it stays where it was)
        assert "<p class='ui-back-line page-only'><a class='ui-cap ui-back' href='/history'>" in drawer
    finally:
        await b.aclose()


async def test_an_empty_waiting_widget_says_nothing_is_waiting(stack: Stack) -> None:
    b = await linked_browser(stack)
    try:
        body = (await b.http.get("/proposals", headers=NAV)).text.split("<main")[1]
        assert "Nothing is waiting." in body and "Every change is reviewed." not in body
    finally:
        await b.aclose()


async def test_the_deck_page_links_its_proposals(stack: Stack) -> None:
    """The banner's Proposals pill (beside Like, Bookmark and Comments) opens the deck's Proposals
    box; without scripts it is a link to the deck's proposals, and the box links there too."""
    b = await linked_browser(stack)
    try:
        page = (await b.http.get("/decks/42", headers=NAV)).text
        assert "<a class='soc prop' href='/proposals?deck_id=42' data-box-open='proposals'>" in page
        assert "<a class='yall' href='/proposals?deck_id=42'>All proposals for this deck" in page
    finally:
        await b.aclose()


def test_cards_use_the_standard_risk_words() -> None:
    cards = Path(__file__).parents[1] / "src" / "mtg_gateway" / "static" / "cards"
    proposal = (cards / "proposal-card.html").read_text()
    assert 'consent: "Your press", destructive: "Delete"' in proposal
    assert "Needs your approval" not in proposal and "Destructive: deletes a deck" not in proposal
    assert "No press needed" in proposal
    assert 'pending: "Waiting"' not in proposal and '"Waiting"' in proposal
    waiting = (cards / "waiting-card.html").read_text()
    assert 'low: "Low", high: "High", consent: "Your press", destructive: "Delete"' in waiting


def test_applied_rows_close_with_the_date_and_undo() -> None:
    from mtg_gateway import proposals_view, ui

    now = 1_800_000_000
    it = {
        "id": "p1",
        "state": "applied",
        "kind": "edit",
        "applied_at": now - 3 * 86400,
        "status_at": 0,
        "created_at": now - 5 * 86400,
        "snapshot_id": "s1",
    }
    when = ui.when(now - 3 * 86400, now=now)
    out = proposals_view._closing_html(it, csrf="tok", replaced_by=None, now=now)
    assert out.startswith(f"Applied {when} · <form method='post' action='/proposals/undo'")
    assert ">3 days ago</time>" in when and ">Undo</button></form>" in out
    # no snapshot: the date alone; an old row without applied_at falls back to when it closed
    plain = proposals_view._closing_html({**it, "snapshot_id": None}, csrf="tok", replaced_by=None, now=now)
    assert plain == f"Applied {when}"
    old = {**it, "applied_at": 0, "status_at": now - 9 * 86400, "snapshot_id": None}
    assert proposals_view._closing_html(old, csrf="tok", replaced_by=None, now=now) == (
        f"Applied {ui.when(now - 9 * 86400, now=now)}"
    )


async def test_a_waiting_proposal_with_no_client_counts_as_other(stack: Stack) -> None:
    """Audit 43b8 (low): the Waiting widget's by-app line called proposals with no client at all
    "No app" where Activity says "Other". The bucket is "Other" here too, and inside the sentence
    it reads "1 from another app", not "1 from other" (audit a629 C6)."""
    b = await linked_browser(stack)
    try:
        gw = stack.h.app.state.gateway
        sub = gw.db._one("SELECT sub FROM users", ())["sub"]
        now = int(time.time())
        for pid, client in (("px1", "app-1"), ("px2", None)):
            gw.db.save_proposal(
                {
                    "id": pid,
                    "owner_sub": sub,
                    "kind": "edit",
                    "deck_id": "42",
                    "deck_name": "Liesa Test Deck",
                    "baseline_fingerprint": "f",
                    "changes": [],
                    "diff_text": "+1 Sol Ring",
                    "expires_at": now + 3600,
                    "created_by_client": client,
                }
            )
        body = (await b.http.get("/proposals", headers=NAV)).text.split("<main")[1]
        widgets = body.split("<section class='ui-widgets'", 1)[1].split("</section>", 1)[0]
        assert "1 from an unnamed assistant, 1 from another app" in widgets, widgets
        assert "from other" not in widgets and "from Other" not in widgets
        assert "No app" not in widgets and "no app" not in widgets  # the row's own mark may say it
    finally:
        await b.aclose()
