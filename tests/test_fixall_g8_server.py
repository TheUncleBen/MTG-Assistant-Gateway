from __future__ import annotations

import asyncio
import html
import re
import threading
import time
from typing import Any

import pytest

from mtg_gateway import admin, card_models_view, modes, notify, pages, report_page, report_view
from mtg_gateway.config import MANAGED_SETTINGS
from mtg_gateway.db import Database
from mtg_gateway.settings_page import _control, shown

from .conftest import Harness, Stack, stack_with
from .test_admin import admin_browser
from .test_admin import gw as gw
from .test_alerts_center import SUB, _act, _member, _price, _quiet
from .test_decks_and_proxy import Browser, call, linked_user, structured
from .test_notify_app import OPTIONS
from .test_tool_reliability import manual as manual
from .test_ui_polish import STATIC

stack_options = stack_with(OPTIONS)

LIMITS = {
    "max_per_minute": 30,
    "min_interval_seconds": 2.0,
    "calls_per_member_per_10_min": 1200,
    "requests": 1027,
    "cache_hits": 25310,
    "retries": 1001,
    "rate_limited": 1002,
    "shared": 1003,
}


def _plan(*kinds: str) -> dict[str, Any]:
    changes = [
        {"id": f"p{n}", "proposal_id": f"p{n}", "kind": k, "summary": f"Change {n}"}
        for n, k in enumerate(kinds)
    ]
    return {
        "count": len(kinds),
        "rows": len(kinds),
        "decks": [{"deck_id": "42", "deck_name": "Atraxa", "changes": changes}],
        "skipped": [],
        "ids": [c["id"] for c in changes],
    }


def _said(page: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", page).split())


async def test_a_binder_changes_review_page_promises_no_undo(manual: Stack) -> None:
    stack = manual
    token = await linked_user(stack)
    col = structured(await call(stack.h, token, "propose_collection_changes", {"add": ["Sol Ring"]}))
    deck = structured(
        await call(
            stack.h,
            token,
            "propose_deck_changes",
            {"deck_id": "42", "changes": [{"action": "add", "name": "Sol Ring", "quantity": 1}]},
        )
    )
    b = Browser(stack.h)
    try:
        await b.login(f"/proposals/{col['proposal_id']}")
        page = (await b.http.get(f"/proposals/{col['proposal_id']}")).text
        assert "Apply to Archidekt?" in page
        assert "Undo can put" not in page and "The gateway has no Undo for this change." in page
        page = (await b.http.get(f"/proposals/{deck['proposal_id']}")).text
        assert "Undo can put your deck back." in page
    finally:
        await b.aclose()


@pytest.mark.parametrize("kind", ["collection", "new_deck", "clone_deck", "custom_cards", "account"])
def test_the_apply_boxes_promise_no_undo_where_there_is_none(kind: str) -> None:
    for made in (pages._apply_box_html, pages._confirm_body):
        said = _said(made(_plan(kind), "c", "x", {}, "/proposals", True))
        assert "Undo can" not in said and "no Undo for this change" in said
        assert "Undo can put" in _said(made(_plan("edit"), "c", "x", {}, "/proposals", True))
        both = _said(made(_plan("edit", kind), "c", "x", {}, "/proposals", True))
        assert "deck changes back" not in both
        assert re.search(r"Undo can put (?:its|the) cards", both) and re.search(
            r"have no Undo|have Undo:", both
        )


@pytest.mark.parametrize(
    ("details", "said"),
    [
        ({"add_tags": ["budget"]}, "Undo doesn't put back a deck's folder, tags or cover."),
        (
            {"add_tags": ["budget"], "name": "New"},
            "Undo can put your deck back, but not its folder, tags or cover.",
        ),
        ({"name": "New"}, "Undo can put your deck back."),
    ],
)
async def test_undo_is_not_promised_for_tags(manual: Stack, details: dict[str, Any], said: str) -> None:
    token = await linked_user(manual)
    made = await call(manual.h, token, "propose_deck_details", {"deck_id": "42", "details": details})
    pid = structured(made)["proposal_id"]
    b = Browser(manual.h)
    try:
        await b.login(f"/proposals/{pid}")
        assert said in html.unescape((await b.http.get(f"/proposals/{pid}")).text)
    finally:
        await b.aclose()


def test_every_text_about_full_auto_names_the_lists_and_categories_that_wait() -> None:
    root = STATIC.parents[2]
    texts = [pages.OK_MESSAGES["mode_auto"]]
    for name in ("docs/CAPABILITIES.md", "docs/ONBOARDING.md", "docs/CONNECT.md"):
        texts.append((root / name).read_text("utf-8"))
    texts.append((root / "plugin/mtg-gateway/skills/mtg-gateway/SKILL.md").read_text("utf-8"))
    for text in texts:
        plain = " ".join(text.split())
        assert re.search(r"change to (?:your|their) lists", plain), plain[:80]
        assert "category change that touches the commander or which cards count in the deck" in plain
    assert "more than 1 entry" in modes.auto_waits_text(1) and "1 entries" not in modes.auto_waits_line(1)


def test_a_limit_of_nothing_is_written_as_no_limit() -> None:
    none = _said(admin._archidekt_stats({**LIMITS, "max_per_minute": 0, "min_interval_seconds": 0}))
    assert "No limit for everyone together; " in none
    assert "0 a minute" not in none and "0 s apart" not in none
    some = _said(admin._archidekt_stats({**LIMITS, "min_interval_seconds": 0}))
    assert "30 a minute for everyone, no set time apart; " in some
    other = _said(admin._archidekt_stats({**LIMITS, "max_per_minute": 0}))
    assert "No limit a minute for everyone, at least 2 s apart; " in other


def test_every_count_of_the_archidekt_rows_has_its_comma() -> None:
    said = _said(admin._archidekt_stats(LIMITS))
    for count in ("1,200 per member", "1,027 sent", "25,310 answered", "1,001 retried", "1,002 slowed"):
        assert count in said
    assert "1,003 shared" in said


async def test_an_admin_disabled_while_pressing_disable_changes_nobody(gw: Harness, monkeypatch) -> None:
    b = await admin_browser(gw)
    try:
        gw.db.upsert_user("user-2", email=None, name="b", preferred_username="b", groups=[])
        csrf = await b.csrf("/admin/users")
        real = gw.db.set_user_disabled

        def late(target: str, disabled: bool, **kw: Any) -> bool:
            assert real("admin-1", True)
            return real(target, disabled, **kw)

        monkeypatch.setattr(gw.db, "set_user_disabled", late)
        await b.http.post("/admin/users/user-2", data={"csrf": csrf, "action": "disable"})
        assert gw.db.get_user("admin-1")["disabled_at"] and not gw.db.get_user("user-2")["disabled_at"]
    finally:
        await b.aclose()


def test_two_admins_who_disable_each_other_never_both_end_disabled(tmp_path) -> None:
    db = Database(tmp_path / "g.db")
    try:
        for n in range(30):
            pair = (f"a{n}", f"b{n}")
            for sub in pair:
                db.upsert_user(sub, email=None, name=sub, preferred_username=sub, groups=[])
            gate = threading.Barrier(2)

            def one(target: str, by: str, gate: threading.Barrier = gate) -> None:
                gate.wait()
                db.set_user_disabled(target, True, by=by)

            both = [threading.Thread(target=one, args=p) for p in (pair, pair[::-1])]
            for t in both:
                t.start()
            for t in both:
                t.join()
            off = [bool(db.get_user(sub)["disabled_at"]) for sub in pair]
            assert off.count(True) == 1, off
    finally:
        db.close()


def test_a_speed_row_ends_in_words_like_the_others() -> None:
    now = time.time()
    page = {
        "route": "/decks",
        "views": 20,
        "p95": 2.0,
        "max": 3.0,
        "mean": 1.0,
        "pacer": 0.0,
        "archidekt": 0.0,
    }
    page |= {"failures": 0, "idp": 0.0}
    card = admin._speed_card(
        {
            "since": now,
            "views": 20,
            "slow": 0,
            "pacer": 0.0,
            "archidekt": 0.0,
            "failures": 0,
            "routes": [page],
        }
    )
    assert "The largest part: the gateway itself." in _said(card)


async def test_the_answer_says_how_many_alerts_were_changed(stack: Stack) -> None:
    b, _key = await _member(stack)
    try:
        await _quiet(stack)
        ids = [await _price(stack, c) for c in ("Sol Ring", "Mox Opal", "Island")]
        assert (await _act(b, "read_all"))["message"] == "3 alerts marked read."
        again = await _act(b, "read_all")
        assert again["changed"] == [] and again["message"] == "No alerts were marked read."
        assert (await _act(b, "read", [999_999]))["message"] == "No alerts were marked read."
        assert (await _act(b, "clear_all"))["message"] == "3 alerts cleared."
        assert (await _act(b, "clear_all"))["message"] == "No alerts were cleared."
        assert (await _act(b, "undo", ids))["message"] == "3 alerts put back in your alerts."
        csrf = await b.csrf("/account/details")
        await _act(b, "clear_all")
        r = await b.http.post(
            "/notifications/act", data={"action": "clear_all", "csrf": csrf}, follow_redirects=True
        )
        assert "No alerts were cleared." in r.text and "All cleared." not in r.text
    finally:
        await b.aclose()


async def test_a_waiting_alert_counts_proposals(stack: Stack) -> None:
    assert notify.waiting_text(1) == "1 proposal from an assistant to apply or reject."
    assert notify.waiting_text(10, "Claude") == "10 proposals from Claude to apply or reject."
    assert "proposals" in notify.KINDS["waiting"].hint and "per deck" in notify.KINDS["waiting"].hint


async def test_alerts_cleared_in_the_second_they_were_read_come_back_read(stack: Stack, monkeypatch) -> None:
    b, _key = await _member(stack)
    try:
        await _quiet(stack)
        old, new = await _price(stack, "Sol Ring"), await _price(stack, "Mox Opal")
        now = time.time()
        monkeypatch.setattr("mtg_gateway.db.time.time", lambda: now)
        db = stack.h.db
        db.set_gateway_alerts_read(SUB, [old])
        assert set(db.dismiss_gateway_alerts(SUB, None)) >= {old, new}
        db.dismiss_gateway_alerts(SUB, [old, new], undo=True)
        assert db.gateway_alert(SUB, old)["read_at"] is not None
        assert db.gateway_alert(SUB, new)["read_at"] is None
    finally:
        monkeypatch.undo()
        await b.aclose()


@pytest.mark.parametrize("action", ["read_all", "clear_all"])
async def test_an_alert_newer_than_the_page_is_left_alone(stack: Stack, action: str) -> None:
    b, _key = await _member(stack)
    try:
        await _quiet(stack)
        await _price(stack, "Sol Ring")
        page = (await b.http.get("/notifications")).text
        form = re.search(
            rf"<form method='post' action='/notifications/act'>(?:(?!</form>).)*{action}.*?</form>", page
        )
        data = dict(re.findall(r"name='(\w+)' value='([^']*)'", form[0]))
        late = await _price(stack, "Mox Opal")
        r = await b.http.post("/notifications/act", data=data, follow_redirects=True)
        row = stack.h.db.gateway_alert(SUB, late)
        assert row["read_at"] is None and row["dismissed_at"] is None
        assert "1 newer alert came in after this list was read." in r.text
        feed = (await b.http.get("/notifications", headers={"Accept": "application/json"})).json()
        assert feed["newest"] == late
    finally:
        await b.aclose()


async def test_saving_one_alert_choice_leaves_the_others_unwritten(stack: Stack) -> None:
    b, _key = await _member(stack)
    try:
        db = stack.h.db
        db.set_pref(SUB, notify.DELIVER_PREF, None)
        csrf = await b.csrf("/account/details")
        data = {"csrf": csrf, "action": "notify_save", "ntfy_on": "1", "deliver_price": "off"}
        r = await b.http.post("/account", data=data, follow_redirects=False)
        assert r.status_code == 303 and "notify_saved" in r.headers["location"], r.headers
        assert db.get_pref(SUB, notify.DELIVER_PREF) == {"price": "off"}
    finally:
        await b.aclose()


async def test_mark_read_from_a_phone_reads_no_more_than_the_limit(stack: Stack) -> None:
    b, key = await _member(stack)
    sent = 0

    async def endless():
        nonlocal sent
        yield b'{"tag":"a-1","x":"'
        for _ in range(200):
            sent += 1
            yield b"x" * 1024
            await asyncio.sleep(0)
        yield b'"}'

    try:
        read: list[int] = []
        import starlette.requests as sr

        real = sr.Request.stream

        async def counted(self):
            async for chunk in real(self):
                read.append(len(chunk))
                yield chunk

        sr.Request.stream = counted
        try:
            r = await stack.h.http.post(
                notify.READ_PATH, content=endless(), headers={"Authorization": f"Bearer {key}"}
            )
        finally:
            sr.Request.stream = real
        assert r.status_code == 404
        assert sum(read) < 8 * 1024
    finally:
        await b.aclose()


def test_the_field_of_a_setting_of_1_names_one_thing() -> None:
    timed = [
        s
        for s in MANAGED_SETTINGS.values()
        if s.unit and s.unit.endswith("s") and s.kind in ("int", "float", "number")
    ]
    assert timed
    for spec in timed:
        one = _said(_control(None, spec, 1, locked=False, described=""))
        assert re.search(rf"\b{spec.unit[:-1]}\b", one) and not re.search(rf"\b{spec.unit}\b", one), one
        assert re.search(rf"\b{spec.unit}\b", _said(_control(None, spec, 2, locked=False, described="")))
        assert shown(spec, 1).endswith(spec.unit[:-1])


def test_a_reports_share_is_of_the_cards_in_the_test_and_never_splits() -> None:
    said = report_view._share(32, 98)
    assert said == "32 of the 98 cards in the test\u00a0(33%)"
    assert "% of the deck" not in report_page.KNOWN_TEXT


def test_the_damage_chart_says_which_games_a_bar_counts() -> None:
    g = {"until_turn": 3, "games": 10, "metrics": {"damage": {"avg_by_turn": [1.0, 2.0, 3.0]}}}
    notes = [n for title, n, _svg in report_view.charts_for(g) if title == "Damage per turn"]
    assert notes == ["Average damage dealt on each turn, in the games still being played that turn."]


def test_removing_a_card_model_is_told_in_the_same_words_everywhere() -> None:
    box = report_page.remove_model_boxes(
        [{"name": "Mine Card"}], removable=frozenset({"mine card"}), csrf="c", report_id="r"
    )
    words = card_models_view.REMOVE_TEXT.format(card="Mine Card")
    assert words in _said(box) and "until a new card model is saved" in words
    assert "until a new card model is saved" in (STATIC / "cardmodels.js").read_text("utf-8")


def test_a_new_description_of_the_same_row_is_no_change_of_the_line() -> None:
    from mtg_gateway import board

    row = {"kind": "add", "name": "Opt", "qty": 1}
    assert board.what_changed([row], [{**row, "row": "Foil, Main deck"}]) == board.what_changed([row], [row])
    assert "Opt" in board.what_changed([row], [{**row, "qty": 2}])
