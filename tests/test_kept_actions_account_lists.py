from __future__ import annotations

import dataclasses
import io
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image, ImageCms

from mtg_gateway import (
    account_lists,
    actions,
    activity_view,
    admin,
    alerts_page,
    alerts_push,
    update_check,
)
from mtg_gateway.decks import BROWSER_CLIENT, DeckError, current_client

from .conftest import FakeIdP, Harness, Stack, make_settings, running, stack_with
from .table_cells import cells
from .test_account_actions import _browser_apply as _apply_review
from .test_account_actions import _help_ready, account_call
from .test_admin import NAVIGATE, _with_admin, admin_browser, member_token
from .test_admin_pages import seed
from .test_alerts_center import _act, _price, _quiet
from .test_alerts_center import _member as _alerts_member
from .test_alerts_push import _arrive, _note, _pushed, _round, _set_up
from .test_approval_modes import _set_mode
from .test_archidekt_parity_gaps import _browser_apply as _apply_purge
from .test_autofill_fields import PAYMENT
from .test_deck_extras import _member, _pid, _post
from .test_decks_and_proxy import call, linked_user, mcp_token, structured
from .test_notify_app import OPTIONS
from .test_scan_browser import _chromium_path

stack_options = stack_with(OPTIONS)
SUB = "user-1"
ROW = {"sub": SUB, "client_id": "claude-app"}


@pytest.fixture
async def gw(tmp_path: Path, idp: FakeIdP):
    settings = make_settings(tmp_path, required_group="mtg-users", admin_group="mtg-admins")
    async with running(_with_admin(Harness(settings, idp))) as h:
        seed(h)
        yield h


def test_a_reload_of_binder_lists_leaves_a_list_that_just_failed_resting() -> None:
    account_lists.count_failed("rest-1", "templates", 100.0)
    try:
        account_lists.read_counts_again("rest-1")
        assert account_lists.count_resting("rest-1", 101.0) == {"templates"}
    finally:
        account_lists.forget_counts("rest-1")


async def test_a_default_category_far_down_a_long_list_is_not_reported_as_missing(stack: Stack) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    await _set_mode(h, "semi")
    ark.account.templates["alice"] = [
        {"id": 1, "name": "Ramp", "includedInDeck": True, "includedInPrice": True, "isPremier": False}
    ]
    ark.account.defaults["alice"] = {n: ["Ramp"] for n in range(1, 151)}
    change = {"op": "set", "card": "Sol Ring", "categories": ["Ramp"]}
    p = structured(
        await call(
            h,
            token,
            "propose_list_change",
            {"which_list": "default_categories", "changes": [change]},
        )
    )
    out = structured(await call(h, token, "apply_proposal", {"proposal_id": p["proposal_id"]}))
    assert ark.account.defaults["alice"][9003] == ["Ramp"]
    assert out["result"]["verified"] is True and out["result"]["mismatches"] == [], out


def test_a_small_crop_of_a_big_jpeg_is_never_decoded_below_the_card_size(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    out = io.BytesIO()
    Image.new("RGB", (4000, 5600), (200, 30, 30)).save(out, format="JPEG", quality=60)
    seen: list[tuple[int, int]] = []
    real = Image.Image.convert

    def spy(self, *a, **kw):
        seen.append(self.size)
        return real(self, *a, **kw)

    monkeypatch.setattr(Image.Image, "convert", spy)
    account_lists.redraw_picture(out.getvalue(), (100, 100, 1000, 1400))
    assert seen[0][0] >= 500 and seen[0][1] >= 700, seen


def test_the_redrawn_card_picture_keeps_none_of_the_files_metadata() -> None:
    exif = Image.Exif()
    exif[0x010E] = "12 Elm St"
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    out = io.BytesIO()
    Image.new("RGB", (500, 700), (9, 9, 9)).save(out, format="JPEG", exif=exif, icc_profile=profile)
    with Image.open(io.BytesIO(account_lists.redraw_picture(out.getvalue()))) as png:
        png.load()
        assert not {"exif", "icc_profile", "comment", "xmp"} & set(png.info), png.info.keys()


async def test_a_huge_help_box_is_refused_before_any_cleaning_work(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    await linked_user(stack)
    _help_ready(stack.ark)
    decks = stack.h.app.state.gateway.decks
    cleaned: list[int] = []
    real = actions.clean_text

    def spy(value: object) -> str:
        cleaned.append(len(str(value)))
        return real(value)

    monkeypatch.setattr(actions, "clean_text", spy)

    async def ask_for_help(goals: str) -> None:
        await decks.propose_action(
            SUB, "deck_help", deck_id="42", help_action="post", goals=goals, issues="word " * 20
        )

    padded = "word " * 20 + " " * 2_000_000
    with pytest.raises(DeckError, match="characters"):
        await ask_for_help(padded)
    assert max(cleaned, default=0) < len(padded)
    await ask_for_help("word " * 20)
    assert len("word " * 20) in cleaned


def _off(stack: Stack, monkeypatch: pytest.MonkeyPatch) -> None:
    decks = stack.h.app.state.gateway.decks
    monkeypatch.setattr(decks, "settings", dataclasses.replace(decks.settings, writes_enabled=False))


async def test_with_writes_off_the_collaborator_form_stops_before_asking_archidekt(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    await linked_user(stack)
    _off(stack, monkeypatch)
    decks = stack.h.app.state.gateway.decks
    n = len(stack.ark.calls)
    with pytest.raises(DeckError) as err:
        await actions.collaborator_by_hand(decks, SUB, "42", "collaborator_add", "nobody")
    assert err.value.kind == "writes_disabled" and stack.ark.calls[n:] == []


async def test_the_collaborator_form_never_reads_who_edits_someone_elses_deck(stack: Stack) -> None:
    await linked_user(stack)
    stack.ark.private.discard(43)
    decks = stack.h.app.state.gateway.decks

    async def editors_read(deck_id: str, username: str) -> list[str]:
        n = len(stack.ark.calls)
        with pytest.raises(DeckError) as err:
            await actions.collaborator_by_hand(decks, SUB, deck_id, "collaborator_remove", username)
        refusals.append(err.value.kind)
        return [p for _m, p in stack.ark.calls[n:] if "editor" in p.lower()]

    refusals: list[str] = []
    token = current_client.set(BROWSER_CLIENT)
    try:
        assert await editors_read("42", "amy")
        assert await editors_read("43", "amy") == []
    finally:
        current_client.reset(token)
    assert refusals[1] == "forbidden", refusals


async def test_reporting_a_custom_card_as_a_card_still_reports_it_as_a_custom_card(stack: Stack) -> None:
    stack.ark.decks[42]["customCards"] = [
        {"id": 99001, "quantity": 1, "card": {"id": 5, "frontName": "My Custom"}}
    ]
    token = await linked_user(stack)
    args = {"action": "report", "deck_id": "42", "report_kind": "card", "card": "My Custom"}
    p = structured(await call(stack.h, token, "propose_account_action", {**args, "message": "Copied"}))
    assert p["ok"], p
    assert p["rows"][0]["text"].startswith("Report the custom card “My Custom”"), p


async def test_a_bad_contest_summary_is_refused_without_asking_archidekt(stack: Stack) -> None:
    token = await linked_user(stack)
    stack.ark.forum_threads[881] = {"title": "Contest", "section": "Contests", "type": 7, "owner": "amy"}
    args = {"deck_id": "42", "contest": "881", "summary": " "}
    await account_call(stack.h, token, "propose_contest_entry", {**args, "summary": "Sea monsters"})
    assert [p for _m, p in stack.ark.calls if "forum" in p or "contest" in p.lower()]
    for listener in stack.h.app.state.gateway.decks.client.write_listeners:
        listener("/decks/42/")
    n = len(stack.ark.calls)
    out = structured(await account_call(stack.h, token, "propose_contest_entry", args))
    assert out["ok"] is False and "needs a summary" in out["message"], out
    asked = [p for _m, p in stack.ark.calls[n:] if "forum" in p or "contest" in p.lower()]
    assert asked == [], asked


async def test_a_sent_report_is_not_flagged_as_unconfirmed(stack: Stack) -> None:
    b, _token = await _member(stack)
    try:
        r = await _post(b, "/decks/42/report-to-archidekt", message="Stolen list.")
        done = await _apply_review(stack.h, _pid(r))
        assert done["state"] == "applied" and "verified" not in done["result"], done
    finally:
        await b.aclose()


async def test_only_rows_archidekt_still_lists_as_removed_are_deleted_for_good(stack: Stack) -> None:
    ark = stack.ark
    token = await linked_user(stack)
    name = ark.decks[42]["cards"][0]["card"]["oracleCard"]["name"]
    gone = ark.add_removed_row(42, name)
    kept = ark.add_removed_row(42, name)
    p = structured(await call(stack.h, token, "propose_delete_deck", {"deck_id": "42", "removed_card": name}))
    assert p["ok"], p
    ark.decks[42]["cards"] = [c for c in ark.decks[42]["cards"] if c["id"] != gone]
    for listener in stack.h.app.state.gateway.decks.client.write_listeners:
        listener("/decks/42/")
    await _apply_purge(stack, p["proposal_id"])
    assert ark.relation_deletes == [kept]


def _names(history: dict[str, str], listed: list[dict] | None = None) -> activity_view.Names:
    db = SimpleNamespace(history_decks=lambda sub: dict(history))
    decks = None
    if listed is not None:
        decks = SimpleNamespace(deck_lists=SimpleNamespace(last=lambda sub, age: (0.0, listed)))
    return activity_view.Names(db, decks)


def _detail_of(event: str, detail: dict, names: activity_view.Names) -> str:
    return activity_view.member_detail_html({**ROW, "event": event, "detail": detail}, names)


def test_a_failure_with_an_unknown_code_is_told_in_words_not_the_code() -> None:
    said = _detail_of("proposal_failed", {"error": "zorp_code_77"}, _names({}))
    assert activity_view.OTHER_ERROR.split()[0] in said and "zorp_code_77" not in said, said


def test_a_deck_is_named_from_history_alone_without_asking_archidekt() -> None:
    assert "Goblins" in _detail_of("proposal_created", {"deck_id": "55"}, _names({"55": "Goblins"}))


def test_a_deck_of_someone_else_is_never_called_removed() -> None:
    names = _names({"55": "Their Elves"}, [{"id": 42, "name": "Mine"}])
    theirs = _detail_of("deck_bookmarked", {"deck_id": "55"}, names)
    assert "Their Elves" in theirs and activity_view.GONE_DECK not in theirs, theirs
    mine = _detail_of("proposal_created", {"deck_id": "55"}, names)
    assert activity_view.GONE_DECK in mine


def test_a_deck_with_no_known_name_is_an_open_deck_link_not_its_id() -> None:
    said = _detail_of("proposal_created", {"deck_id": "987654"}, _names({}))
    assert "Open deck" in said and ">987654<" not in said, said


async def test_an_admin_unlink_shows_once_in_the_members_log(gw: Harness) -> None:
    await member_token(gw)
    gw.db.save_link("user-2", username="arch", user_id="9", secret_enc="x")
    b = await admin_browser(gw)
    try:
        csrf = await b.csrf("/admin/users")
        r = await b.http.post(
            "/api/v1/admin/users/user-2", json={"action": "unlink"}, headers={"X-CSRF-Token": csrf}
        )
        assert r.status_code == 200, r.text
    finally:
        await b.aclose()
    mine = [r["event"] for r in gw.db.audit_recent(50) if r["sub"] == "user-2" and "unlink" in r["event"]]
    assert mine == ["archidekt_unlinked"], mine


@pytest.mark.parametrize(
    ("states", "width", "rows"),
    [
        (3, "42em", [3]),
        (4, "42em", [4]),
        (4, "33em", [4]),
        (4, "20em", [2, 2]),
        (3, "33em", [3]),
    ],
)
def test_the_proposal_labels_on_the_overview_never_leave_one_alone_under_three(
    states: int, width: str, rows: list[int]
) -> None:
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    counts = dict.fromkeys(("applied", "pending", "rejected", "failed")[:states], 15)
    labels = admin._proposal_labels(counts)
    page_html = (
        f"<style>{admin.ADMIN_CSS} svg{{width:1em;height:1em}} .lg>*{{white-space:nowrap;width:6em}}</style>"
        f"<div class='adm'><div class='wdg' style='width:{width}'>"
        f"<div class='det' style='display:flex;flex-wrap:wrap'>{labels}</div></div></div>"
    )
    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            page.set_content(page_html)
            tops = page.eval_on_selector_all(
                ".lbls .lg > *", "els => els.map(e => Math.round(e.getBoundingClientRect().top))"
            )
        finally:
            browser.close()
    assert [tops.count(t) for t in sorted(set(tops))] == rows, tops


async def test_how_to_update_is_offered_once_by_the_updates_panel(
    gw: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    update_check.UpdateChecker(True)
    found = {"at": 1_800_000_000, "ok": True, "latest": "v2099.01.01", "error": None}
    for key, value in {**found, "url": update_check.RELEASES_PAGE}.items():
        monkeypatch.setitem(update_check.last, key, value)
    b = await admin_browser(gw)
    try:
        text = (await b.http.get("/admin", headers=NAVIGATE)).text
        assert "2099.01.01" in text
        assert text.count(">How to update<") == 1, text.count(">How to update<")
    finally:
        await b.aclose()


async def test_the_card_models_search_box_never_reads_as_a_payment_field(gw: Harness) -> None:
    b = await admin_browser(gw)
    try:
        text = (await b.http.get("/admin/models", headers=NAVIGATE)).text
        form = text.split("action='/admin/models'>", 1)[1].split("</form>", 1)[0]
        box = form.split("<select", 1)[0]
        words = re.findall(r"(?:aria-label|placeholder|name|id)='([^']*)'", box)
        words += re.findall(r"<span class='sr-only'>([^<]*)</span>", box)
        assert words and not [w for w in words if PAYMENT.search(w)], words
    finally:
        await b.aclose()


async def test_an_unchanged_card_model_says_not_changed_in_words(gw: Harness) -> None:
    b = await admin_browser(gw)
    try:
        text = (await b.http.get("/admin/models", headers=NAVIGATE)).text
        changed = cells(text, "sm-hide", "Changed")
        assert [c for c in changed if "Not changed" in c] and not [c for c in changed if c.startswith("—")]
    finally:
        await b.aclose()


async def test_dismissing_an_alert_takes_its_message_off_the_phone(stack: Stack) -> None:
    b, key = await _alerts_member(stack)
    try:
        await _quiet(stack)
        aid = await _price(stack)
        await stack.gw.notifier.drain()
        before = list(stack.ntfy.deleted)
        await _act(b, "dismiss", [aid])
        await stack.gw.notifier.drain()
        assert stack.ntfy.deleted[len(before) :] == [f"/{key}/a-{aid}"]
    finally:
        await b.aclose()


async def test_an_assistant_is_not_given_archidekts_alerts_a_second_time(stack: Stack) -> None:
    await linked_user(stack)
    await mcp_token(stack.h)
    await stack.gw.notifier.drain()
    state = stack.h.app.state.gateway
    for kind, title in (("archidekt", "From the site"), ("report", "From the gateway")):
        state.db.add_gateway_alert(SUB, kind, title, "words", "/history", kind=kind)
    titles = [a["title"] for a in alerts_page.assistant_view(state, SUB)]
    assert "From the gateway" in titles and "From the site" not in titles, titles


async def test_what_is_remembered_about_seen_alerts_holds_none_of_their_words(stack: Stack) -> None:
    b, watch = await _set_up(stack)
    try:
        await _round(watch)
        _arrive(stack, _note("bob replied about my secret combo", selfId=7))
        await _round(watch)
        assert len(_pushed(stack)) == 1
        kept = json.dumps(stack.h.db.get_pref(SUB, alerts_push.ALERTS_STATE))
        assert "secret combo" not in kept, kept
    finally:
        await b.aclose()


async def test_a_new_alert_after_the_bell_was_opened_reaches_the_phone(stack: Stack) -> None:
    b, watch = await _set_up(stack)
    try:
        await _round(watch)
        _arrive(stack, _note("bob replied", selfId=7), _note("amy replied", selfId=8))
        assert (await b.http.get("/notifications", headers={"Accept": "application/json"})).is_success
        stack.ark.account.notes["alice"] = [{**n, "seen": True} for n in stack.ark.account.notes["alice"]]
        _arrive(stack, _note("cat replied", selfId=9))
        await _round(watch)
        assert [m["message"] for m in _pushed(stack)] == ["cat replied"]
    finally:
        await b.aclose()


async def test_a_round_never_carries_over_a_requests_client(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    watch = stack.gw.alerts
    seen: list[object] = []

    async def check(sub: str) -> dict:
        seen.append(current_client.get())
        return {}

    monkeypatch.setattr(watch, "members", lambda: [SUB])
    monkeypatch.setattr(watch, "check", check)
    token = current_client.set("some-request")
    try:
        assert await watch.run_round() == 1
    finally:
        current_client.reset(token)
    assert seen != ["some-request"] and len(seen) == 1, seen


@pytest.mark.parametrize("error", ["unavailable", "rate_limited"])
async def test_a_struggling_archidekt_leaves_the_other_members_for_the_next_round(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, error: str
) -> None:
    watch = stack.gw.alerts
    looked: list[str] = []

    async def check(sub: str) -> dict:
        looked.append(sub)
        return {"error": error}

    monkeypatch.setattr(watch, "members", lambda: ["a", "b", "c"])
    monkeypatch.setattr(watch, "check", check)
    await watch.run_round()
    assert looked == ["a"]
