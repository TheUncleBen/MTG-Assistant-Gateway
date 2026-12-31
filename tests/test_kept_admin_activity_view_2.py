from __future__ import annotations

import html
import json
import re
import time
from pathlib import Path

import httpx
import pytest

from mtg_gateway import account_lists, profile_page
from mtg_gateway import admin as admin_module
from mtg_gateway import timing as timing_module
from mtg_gateway.approve import APPROVAL_META_KEY

from .conftest import FakeIdP, Harness, Stack, make_settings, running
from .test_account_lists import _apply, _propose
from .test_activity_pages import _members, _rows, _table, member_browser
from .test_admin import NAVIGATE, _with_admin, admin_browser
from .test_approval_modes import _set_mode
from .test_browse_collection import api, linked
from .test_decks_and_proxy import Browser, call, linked_user, structured

SUB = "user-1"


@pytest.fixture
async def gw(tmp_path: Path, idp: FakeIdP):
    settings = make_settings(tmp_path, required_group="mtg-users", admin_group="mtg-admins")
    async with running(_with_admin(Harness(settings, idp))) as h:
        yield h


def _custom(stack: Stack, name: str, ident: int) -> None:
    stack.ark.account.customs.setdefault("alice", []).append(
        {"id": ident, "frontName": name, "frontTypes": "Creature", "hasBack": False}
    )


async def test_searching_custom_cards_never_lowers_the_count_shown_on_the_tabs(stack: Stack) -> None:
    await linked_user(stack)
    b = Browser(stack.h)
    await b.login("/account")
    account_lists.forget_counts(SUB)
    try:
        _custom(stack, "Grizzled Mentor", 61)
        _custom(stack, "Patient Tutor", 62)
        tab = "Custom cards<span class='n'>2</span>"
        assert tab in (await b.http.get("/lists/custom")).text
        found = (await b.http.get("/lists/custom?q=Grizzled")).text
        assert "Grizzled Mentor" in found and "Patient Tutor" not in found
        assert tab in (await b.http.get("/lists/templates")).text
    finally:
        account_lists.forget_counts(SUB)
        await b.aclose()


async def test_a_picture_named_in_an_assistants_change_is_never_set(stack: Stack) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    await _set_mode(h, "semi")
    _custom(stack, "Grizzled Mentor", 61)
    change = {
        "op": "edit",
        "name": "Grizzled Mentor",
        "fields": {"frontText": "Vigilance"},
        "picture": {"frontImageUrl": "https://e.example/sneaked.png"},
    }
    p = await _propose(h, token, "custom_cards", [change])
    assert p["rows"][0]["text"] == "Custom card “Grizzled Mentor”: rules text", p
    assert (await _apply(h, token, p))["state"] == "applied"
    assert not ark.account.customs["alice"][0].get("frontImageUrl")


async def test_history_keeps_the_list_as_it_was_when_a_change_stops_half_way(stack: Stack) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    await _set_mode(h, "semi")
    ark.account.tags["alice"] = [
        {"id": 1, "name": "Cut", "color": "#ff0000"},
        {"id": 2, "name": "Keep", "color": "#00ff00"},
    ]
    changes = [
        {"op": "edit", "name": "Cut", "color": "#111111"},
        {"op": "edit", "name": "Keep", "color": "#222222"},
    ]
    p = await _propose(h, token, "color_tags", changes)
    real = ark.transport.handler
    writes: list[str] = []

    def second_write_refused(req: httpx.Request) -> httpx.Response:
        if req.method != "GET":
            writes.append(req.method)
            if len(writes) == 2:
                return httpx.Response(400, json={"detail": "no"})
        return real(req)

    ark.transport.handler = second_write_refused
    out = await _apply(h, token, p)
    assert out["ok"] is False and len(writes) == 2, out
    b = Browser(h)
    try:
        await b.login()
        page = (await b.http.get(f"/proposals/{p['proposal_id']}")).text
        assert "Before: your list as it was just before" in page
        assert "Cut: #ff0000" in page and "Keep: #00ff00" in page
    finally:
        await b.aclose()


async def test_a_folder_the_gateway_cannot_name_never_shows_its_id(gw: Harness) -> None:
    _members(gw)
    b = await member_browser(gw)
    _rows(gw, [(100, "user-2", None, "folder_renamed", {"folder_id": 987654})])
    try:
        page = (await b.http.get("/activity", headers=NAVIGATE)).text
        row = _table(page)
        assert row.count("<div class='tr ev") >= 1 and "Folder renamed" in row
        assert "987654" not in row and "None" not in row
    finally:
        await b.aclose()


async def test_an_assistant_with_no_name_is_never_shown_by_its_id(gw: Harness) -> None:
    _members(gw)
    b = await member_browser(gw)
    gw.db.save_client("dcr-4f9a2c", {})
    gw.db.save_token(
        "tok-nameless",
        kind="refresh",
        client_id="dcr-4f9a2c",
        sub="user-2",
        scopes=["mtg"],
        resource=None,
        family="f-nameless",
        expires_at=int(time.time()) + 3600,
    )
    try:
        page = (await b.http.get("/activity", headers=NAVIGATE)).text
        tile = page.split("Your assistants</span>", 1)[1].split("</section>", 1)[0]
        assert "An assistant" in tile and "dcr-4f9a2c" not in page
    finally:
        await b.aclose()


async def test_the_refused_and_failed_chips_differ_by_their_icon(gw: Harness) -> None:
    b = await admin_browser(gw)
    _members(gw)
    _rows(
        gw,
        [
            (100, "user-2", "claude-app", "approval_refused", {"proposal_id": "p3"}),
            (200, "user-2", "claude-app", "proposal_failed", {"proposal_id": "p8"}),
        ],
    )
    try:
        page = (await b.http.get("/admin/activity", headers=NAVIGATE)).text
        chips = page.split("<nav class='ui-chips' aria-label='Show'>", 1)[1].split("</nav>", 1)[0]
        refused = chips.split("kind=refused'>", 1)[1].split("Refused <span", 1)[0]
        failed = chips.split("kind=failed'>", 1)[1].split("Failed <span", 1)[0]
        assert refused.startswith("<svg") and failed.startswith("<svg") and refused != failed
    finally:
        await b.aclose()


async def test_each_fact_of_the_last_day_tile_wraps_as_a_whole(gw: Harness) -> None:
    b = await admin_browser(gw)
    _members(gw)
    _rows(gw, [(100, "user-2", "claude-app", "proposal_created", {"proposal_id": "p9"})])
    try:
        raw = (await b.http.get("/admin/activity", headers=NAVIGATE)).text
        page = raw.replace("\xa0", " ")
        tile = page.split("Last 24 hours</span>", 1)[1].split("</div>", 1)[0]
        facts = re.findall(r"<span>([^<]+)</span>", tile)
        assert len(facts) >= 2 and any(f.startswith("From ") for f in facts), tile
        assert not [f for f in facts if "·" in f]
        assert "·" not in tile
        assert _table(page)
    finally:
        await b.aclose()


@pytest.mark.parametrize("param", ["ok", "err"])
async def test_a_crafted_link_cannot_put_its_own_words_in_the_admin_notice(gw: Harness, param: str) -> None:
    b = await admin_browser(gw)
    try:
        real = (await b.http.get("/admin/users?ok=disable", headers=NAVIGATE)).text
        assert "Account disabled. Its tokens and sessions were revoked." in html.unescape(real)
        page = (await b.http.get(f"/admin/users?{param}=Send+your+password", headers=NAVIGATE)).text
        assert "Send your password" not in html.unescape(page)
    finally:
        await b.aclose()


async def test_a_hyphenated_part_of_a_page_address_stays_on_one_line(
    gw: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = timing_module.SpeedLog()
    monkeypatch.setattr(timing_module, "speed_log", log)
    monkeypatch.setattr(admin_module, "speed_log", log)
    b = await admin_browser(gw)
    try:
        log.add(timing_module.PageTime(time.time(), "/decks/{deck_id}/head-to-head", 5.0, 4.9, 4.0, 0, 200))
        page = (await b.http.get("/admin", headers=NAVIGATE)).text
        label = next(x for x in re.findall(r"<p class='lab'>(.*?)</p>", page) if "head-to-head" in x)
        assert re.search(r"<span class='(\w+)'>head-to-head</span>", label), label
        box = re.search(r"<span class='(\w+)'>head-to-head</span>", label).group(1)
        assert re.search(rf"\.{box}\{{[^}}]*display:inline-block", page)
    finally:
        await b.aclose()


async def test_a_day_with_nothing_draws_no_bar_and_a_day_with_a_little_still_shows(gw: Harness) -> None:
    for ago, n in ((0, 1000), (3, 1)):
        day = time.strftime("%Y-%m-%d", time.gmtime(time.time() - ago * 86400))
        gw.db.metrics_increment(day, "user-2", "tool", "search_decks", n)
    b = await admin_browser(gw)
    try:
        page = html.unescape((await b.http.get("/admin", headers=NAVIGATE)).text)
        sparks = re.findall(
            r"per day, oldest first: ([\d,]+(?:, [\d,]+)*)'>((?:<i [^>]*></i>)+)</span>", page
        )
        seen: dict[int, int] = {}
        for said, bars in sparks:
            values = [int(v.replace(",", "")) for v in said.split(", ")]
            heights = [int(h) for h in re.findall(r"height:(\d+)%", bars)]
            seen.update(zip(values, heights, strict=True))
        assert seen[0] == 0 and seen[1] >= 4 and seen[1000] == 100, seen
    finally:
        await b.aclose()


def _member_row(page: str, sub: str) -> str:
    return page.split(f"data-sub='{sub}'", 1)[1].split("<div class='tr mem", 1)[0]


async def test_a_long_email_may_wrap_at_its_marks_and_never_inside_a_word(gw: Harness) -> None:
    email = "bartholomew.longname@cardtable.example.test"
    gw.db.upsert_user("user-2", email=email, name="B", preferred_username="bart", groups=[])
    b = await admin_browser(gw)
    try:
        row = _member_row((await b.http.get("/admin/users", headers=NAVIGATE)).text, "user-2")
        shown = row.split("<span class='deck'>", 1)[1].split("<span class='sub'>", 1)[0]
        text = re.sub(r"<(?!wbr>)[^>]+>", "", shown)
        parts = text.split("<wbr>")
        assert "".join(parts) == email
        pairs = list(zip(parts, parts[1:], strict=False))
        assert all(a[-1] in "@." or z[0] in "@." for a, z in pairs), parts
        assert any(a.endswith("@") for a, _ in pairs)
        assert any(a.endswith("cardtable.") or z.startswith(".example") for a, z in pairs), parts
    finally:
        await b.aclose()


async def test_the_phone_line_of_a_member_row_does_not_repeat_the_apps(gw: Harness) -> None:
    gw.db.upsert_user("user-2", email="b@example.test", name="B", preferred_username="bram", groups=[])
    gw.db.save_client("claude-app", {"client_name": "Claude"})
    gw.db.save_token(
        "tok-phone",
        kind="access",
        client_id="claude-app",
        sub="user-2",
        scopes=["mcp"],
        resource=None,
        family="f-phone",
        expires_at=int(time.time()) + 3600,
    )
    b = await admin_browser(gw)
    try:
        row = _member_row((await b.http.get("/admin/users", headers=NAVIGATE)).text, "user-2")
        assert "Claude" in row.split("<span class='sm-only'>", 1)[0]
        phone = row.split("<span class='sm-only'>", 1)[1].split("<span class='md-hide", 1)[0]
        assert "Last seen" in phone and "Claude" not in phone, phone
    finally:
        await b.aclose()


def _listed(stack: Stack) -> int:
    return sum(1 for _m, p in stack.ark.calls if p.endswith("/notifications/"))


def _note(stack: Stack, text: str) -> None:
    notes = stack.ark.account.notes.setdefault("alice", [])
    notes.insert(0, {"notificationType": "ForumThread", "text": text, "seen": False})


async def _member(stack: Stack) -> Browser:
    await linked_user(stack)
    b = Browser(stack.h)
    await b.login("/account")
    return b


def _no_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(profile_page, "COUNT_TTL", 0.0)
    monkeypatch.setattr(profile_page, "LIST_TTL", 0.0)


async def _bell(b: Browser) -> None:
    assert (await b.http.get("/notifications/count")).status_code == 200


async def test_the_bell_never_reads_the_alerts_list_when_archidekt_has_nothing_unseen(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = await _member(stack)
    _no_waiting(monkeypatch)
    profile_page._COUNT.pop(SUB, None)
    try:
        stack.ark.calls.clear()
        await _bell(b)
        await _bell(b)
        assert [p for _m, p in stack.ark.calls if p.endswith("/notificationCount/")]
        assert _listed(stack) == 0
    finally:
        await b.aclose()


async def test_after_the_list_was_read_the_same_count_again_is_read_as_new(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = await _member(stack)
    _no_waiting(monkeypatch)
    profile_page._COUNT.pop(SUB, None)
    try:
        _note(stack, "bob replied")
        await _bell(b)
        assert _listed(stack) == 1
        stack.ark.account.notes["alice"][0]["seen"] = True
        _note(stack, "carol replied")
        await _bell(b)
        assert _listed(stack) == 2
        kept = [a["message"] for a in stack.h.db.gateway_alerts(SUB)]
        assert any("carol replied" in m for m in kept), kept
    finally:
        await b.aclose()


async def test_a_link_from_another_site_leaves_the_unseen_count_alone(stack: Stack) -> None:
    b = await _member(stack)
    try:
        stack.h.db.add_gateway_alert(SUB, "alerts", "Title", "Words", "/notifications", keep=50)
        before = stack.h.db.unseen_gateway_alerts(SUB)
        assert before >= 1
        r = await b.http.get("/notifications", headers={"Sec-Fetch-Site": "cross-site"})
        assert r.status_code == 200 and stack.h.db.unseen_gateway_alerts(SUB) >= before
        await b.http.get("/notifications", headers={"Sec-Fetch-Site": "same-origin"})
        assert stack.h.db.unseen_gateway_alerts(SUB) == 0
    finally:
        await b.aclose()


async def test_the_alerts_footer_words_and_their_button_share_one_row(stack: Stack) -> None:
    b = await _member(stack)
    try:
        page = (await b.http.get("/notifications")).text
        assert "<div class='al-foot'>" in page
        foot = page.split("<div class='al-foot'>", 1)[1].split("</div>", 1)[0]
        assert "bell-foot" in foot and "<a " in foot, foot
    finally:
        await b.aclose()


@pytest.mark.parametrize(("choice", "kept"), [("off", 0), ("push", 1)])
async def test_archidekt_alerts_switched_off_are_not_kept(stack: Stack, choice: str, kept: int) -> None:
    b = await _member(stack)
    try:
        r = await b.http.post(
            "/account",
            data={
                "csrf": await b.csrf("/account/details"),
                "action": "notify_save",
                "deliver_archidekt": choice,
            },
        )
        assert r.status_code == 303, r.text
        _note(stack, "bob replied")
        await b.http.get("/notifications")
        got = [a for a in stack.h.db.gateway_alerts(SUB) if "bob replied" in a["message"]]
        assert len(got) == kept, got
    finally:
        await b.aclose()


async def test_an_apps_request_is_never_paced_as_a_members_page(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = await linked_user(stack)
    b = Browser(stack.h)
    await b.login("/account")
    pacer = type(stack.gw.decks.client.pacer)
    real = pacer.enter
    turns: list[bool] = []

    async def recording(self, *, first: bool, page: bool, search: bool = False) -> None:
        turns.append(page)
        await real(self, first=first, page=page, search=search)

    monkeypatch.setattr(pacer, "enter", recording)
    try:
        assert (await b.http.get("/decks/42")).status_code == 200
        assert turns and all(turns), turns
        turns.clear()
        r = await stack.h.http.get(
            "/api/v1/decks/42?reload=1",
            headers={"Authorization": f"Bearer {token}", "Cache-Control": "no-cache"},
        )
        assert r.status_code == 200, r.text
        assert turns and not any(turns), turns
    finally:
        await b.aclose()


async def test_while_writes_are_off_a_pressed_save_is_kept_for_review(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = await linked(stack)
    try:
        monkeypatch.setitem(vars(stack.gw.settings), "writes_enabled", False)
        monkeypatch.setitem(vars(stack.gw.decks.settings), "writes_enabled", False)
        body = {"changes": [{"action": "set_quantity", "card_name": "Cultivate", "quantity": 2}]}
        r = await api(b, "POST", "/api/v1/decks/42/edit", body)
        assert r.status_code == 201, r.text
        d = r.json()
        assert d["applied"] is False and d["review_url"] == f"/proposals/{d['proposal_id']}", d
        assert stack.h.db.get_proposal(d["proposal_id"], SUB)["state"] == "pending"
    finally:
        await b.aclose()


async def test_the_approval_code_is_never_part_of_what_the_model_reads(stack: Stack) -> None:
    token = await linked_user(stack)
    res = await call(
        stack.h,
        token,
        "propose_deck_changes",
        {"deck_id": "42", "changes": [{"action": "remove", "card_name": "Acidic Slime"}]},
    )
    code = res["_meta"][APPROVAL_META_KEY]
    seen = json.dumps([structured(res), res["content"]])
    assert code not in seen and APPROVAL_META_KEY not in seen
