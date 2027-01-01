from __future__ import annotations

import asyncio
import html
import re
import time
from typing import Any

import pytest

from mtg_gateway import decks as decks_mod
from mtg_gateway import pages, proposals_view
from mtg_gateway.clickguard import form_stamp

from .conftest import Harness, Stack, aged_stamp, stack_with
from .test_app_signin import APP_UA, browser_leg, client, code_from, pair
from .test_app_signin import harness as harness
from .test_decks_and_proxy import call, structured
from .test_notify_app import OPTIONS
from .test_tool_reliability import manual as manual
from .test_track_a_pages import SUB, _add, _propose, _signed_in

stack_options = stack_with(OPTIONS)


def said(page: str) -> str:
    page = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", page, flags=re.S)
    return " ".join(re.sub(r"<[^>]+>", " ", html.unescape(page)).replace("\u00a0", " ").split())


async def undo_fields(stack: Stack, b: Any, pid: str) -> dict[str, str]:
    page = (await b.http.get(f"/proposals/{pid}")).text
    form = re.search(
        r"<form method='post' action='/proposals/undo' class='undo' data-undo-box>(.*?)</form>", page
    )
    assert form
    look = await b.http.post(
        "/proposals/undo", data=dict(re.findall(r"name='([a-z_]+)' value='([^']*)'", form.group(1)))
    )
    asks = look.text[look.text.index("id='undo-confirm'") :]
    fields = dict(re.findall(r"name='([a-zA-Z_0-9-]+)' value='([^']*)'", asks))
    fields["action"] = "undo"
    return fields


async def test_reject_names_what_was_applied_meanwhile(stack: Stack) -> None:
    h = stack.h
    token, b = await _signed_in(stack)
    try:
        gone = await _propose(h, token, _add("Opt"))
        kept = await _propose(h, token, _add("Delver of Secrets"))
        csrf = await b.csrf("/proposals")
        await h.app.state.gateway.decks.apply(SUB, gone, via="review_page")
        form = f"csrf={csrf}&action=reject&sure=1&back=/proposals"
        head = {"Content-Type": "application/x-www-form-urlencoded"}
        r = await b.http.post("/proposals/select", content=f"{form}&pick={gone}", headers=head)
        text = said(r.text)
        assert r.status_code == 409 and "Not rejected" in text and "it was applied before" in text
        assert "Nothing was sent" not in text and h.db.get_proposal(gone, SUB)["state"] == "applied"
        r = await b.http.post("/proposals/select", content=f"{form}&pick={gone}&pick={kept}", headers=head)
        text = said(r.text)
        assert "1 of 2 rejected" in text and "1 change was rejected." in text
        assert f"/proposals/{gone}" in r.text and f"/proposals/{kept}'" not in r.text
        assert h.db.get_proposal(kept, SUB)["state"] == "rejected"
        r = await b.http.post("/proposals/select", content=f"{form}&pick={kept}", headers=head)
        assert r.status_code == 303 and r.headers["location"] == "/proposals?ok=rejected_some"
    finally:
        await b.aclose()


@pytest.mark.parametrize("fails", [True, False])
async def test_undo_says_done_only_once_it_is(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, fails: bool
) -> None:
    h, d = stack.h, stack.gw.decks
    token, b = await _signed_in(stack)
    try:
        pid = await _propose(h, token, _add("Opt"))
        await d.apply(SUB, pid, via="review_page")
        fields = await undo_fields(stack, b, pid)
        fields["shown"] = aged_stamp(h.settings, f"undo:{SUB}:{fields['snapshot']}")
        monkeypatch.setattr(decks_mod, "APPLY_WAIT_SECONDS", 0)
        held, slow = asyncio.Event(), d._apply_slotted

        async def waits(*a: Any, **k: Any) -> Any:
            await held.wait()
            if fails:
                stack.ark.decks[42]["cards"][3]["quantity"] += 1
            return await slow(*a, **k)

        monkeypatch.setattr(d, "_apply_slotted", waits)
        r = await b.http.post("/proposals/undo", data=fields)
        where = r.headers["location"]
        undo = where.split("/")[-1].split("?")[0]
        first = said((await b.http.get(where)).text)
        assert "Undone." not in first and "could not be applied" not in first
        assert "Applying." in first and "data-applied-live" in (await b.http.get(where)).text
        held.set()
        await d.settled(undo) if hasattr(d, "settled") else await asyncio.sleep(1)
        state = h.db.get_proposal(undo, SUB)["state"]
        after = said((await b.http.get(where)).text)
        assert ("Undone." in after) == (state == "applied") == (not fails), (state, after[:400])
    finally:
        await b.aclose()


@pytest.mark.parametrize(
    ("details", "words"),
    [
        ({"add_tags": ["budget"]}, "Undo doesn't put back a deck's folder, tags or cover."),
        (
            {"add_tags": ["budget"], "name": "New"},
            "Undo can put your deck back, but not its folder, tags or cover.",
        ),
    ],
)
async def test_every_place_promises_the_same_undo(manual: Stack, details: dict[str, Any], words: str) -> None:
    token, b = await _signed_in(manual)
    made = await call(manual.h, token, "propose_deck_details", {"deck_id": "42", "details": details})
    pid = structured(made)["proposal_id"]
    try:
        csrf = await b.csrf("/proposals")
        form = {"csrf": csrf, "pick": pid, "action": "apply", f"v_{pid}": "1"}
        box = (await b.http.post("/proposals/select", data={**form, "box": "1"})).json()["box"]
        full = (await b.http.post("/proposals/select", data=form)).text
        review = (await b.http.get(f"/proposals/{pid}")).text
        for page in (box, full, review):
            assert words in said(page)
            assert "Undo can put the cards back" not in page and "cards and details back" not in page
        edit = await _propose(manual.h, token, _add("Opt"))
        both = f"csrf={csrf}&action=apply&box=1&pick={pid}&pick={edit}&v_{pid}=1&v_{edit}=1"
        r = await b.http.post(
            "/proposals/select", content=both, headers={"Content-Type": "application/x-www-form-urlencoded"}
        )
        text = said(r.json()["box"])
        assert "Undo can put the cards back." in text
        assert "Undo doesn't put back a deck's folder, tags or cover." in text
    finally:
        await b.aclose()


def _counted(rows: list[dict[str, Any]]) -> tuple[str, int]:
    text, _counts, net = pages._change_rows(rows, "")
    return said(text), net


def test_net_counts_only_the_cards_in_the_deck() -> None:
    row = {"name": "Opt", "before": "Maybeboard", "after": "Instant", "zone": "side"}
    text, net = _counted([{"kind": "category", **row, "enters": 1}])
    assert net == 1 and "Move into deck" in text and "+1" in text
    assert _counted([{"kind": "add", "name": "Opt", "qty": 2, "zone": "side"}])[1] == 0
    assert _counted([{"kind": "remove", "name": "Opt", "qty": 2, "zone": "side"}])[1] == 0
    assert _counted([{"kind": "change", "name": "Opt", "before": 1, "after": 3, "zone": "side"}])[1] == 0
    assert _counted([{"kind": "category", "name": "Opt", "leaves": 2}])[1] == -2
    assert _counted([{"kind": "add", "name": "Opt", "qty": 2}])[1] == 2


async def test_net_is_the_size_after_less_the_size_before(stack: Stack) -> None:
    token, b = await _signed_in(stack)
    try:
        stack.ark.add_side_row(42, "Sol Ring")
        size = sum((await stack.gw.decks.get_deck(SUB, 42)).counts_by_name().values())
        first = await _propose(
            stack.h, token, [{"action": "add", "card_name": "Opt", "quantity": 2, "zone": "side"}]
        )
        page = said((await b.http.get(f"/proposals/{first}")).text)
        net = int(re.search(r"Net ([+-]?\d+) card", page).group(1))
        after = int(re.search(r"Once applied: (\d+) card", page).group(1))
        assert net == after - size
        await stack.gw.decks.apply(SUB, first, via="review_page")
        then = await _propose(
            stack.h,
            token,
            [{"action": "set_category", "card_name": "Opt", "category": "Instant", "zone": "side"}],
        )
        page = said((await b.http.get(f"/proposals/{then}")).text)
        net = int(re.search(r"Net ([+-]?\d+) card", page).group(1))
        after = int(re.search(r"Once applied: (\d+) card", page).group(1))
        assert net == after - size and "Move into deck" in page
    finally:
        await b.aclose()


def _item(pid: str, **more: Any) -> dict[str, Any]:
    return {
        "id": pid,
        "kind": "edit",
        "deck_id": "42",
        "deck_name": "Sample",
        "state": "applied",
        "status": None,
        "risk": "low",
        "app": "You",
        "created_at": 100,
        "expires_at": 10**10,
        "applied_at": 100,
        "status_at": 100,
        "snapshot_id": "s1",
        "untied": False,
        **more,
    }


def test_the_undo_tile_names_its_deck() -> None:
    items = [_item("a"), _item("b", kind="create_deck", deck_name="Brew", applied_at=200, snapshot_id=None)]
    page = proposals_view.widgets_html({"items": items}, proposals_view.read_query({}), "c", now=300)
    assert "to Brew" in page and "Undo on Sample" in said(page) and "Undo last apply" not in page


def test_the_low_risk_link_shows_every_change_it_counts() -> None:
    items = [_item("a", state="pending"), _item("b", state="pending", deck_id="43", risk="consent")]
    query = proposals_view.read_query({"deck_id": "43", "q": "x", "order": "old"})
    page = html.unescape(proposals_view.widgets_html({"items": items}, query, "c", now=300))
    for word in ("check=low", "risk=press"):
        href = next(x for x in re.findall(r"href='([^']*)'", page) if word in x)
        assert "deck_id" not in href and "q=" not in href and "order=old" in href


def test_the_sentence_counts_your_own_changes_too() -> None:
    assert "yours and your assistants'" in proposals_view.PAGE_SUB


@pytest.mark.parametrize("state", ["expired", "rejected", "withdrawn", "replaced", "failed", "applied"])
@pytest.mark.parametrize("kind", ["edit", "details", "categories", "action", "lists"])
def test_a_closed_proposal_promises_no_change(state: str, kind: str) -> None:
    _rows, _labels, waiting, _aria = pages._proposal_parts({"kind": kind, "rows": [], "diff": ""})
    words = pages._rows_heading({"state": state, "kind": kind}, waiting)
    assert "will" not in words
    assert pages._rows_heading({"state": "pending", "kind": kind}, waiting) == waiting


def test_other_proposals_are_called_proposals() -> None:
    p = {"state": "pending", "deck_id": "42"}
    assert "14 other proposals also wait on this deck." in said(pages._also_waiting(p, [{"id": 1}] * 14))
    assert "1 other proposal also waits on this deck." in said(pages._also_waiting(p, [{"id": 1}]))


def _run(**more: Any) -> dict[str, Any]:
    line = {"proposal_id": "p1", "summary": "Add 1 Opt", "deck_name": "Sample", "why": "x"}
    return {"state": "done", "applied": [], "failed": [], "not_sent": [line], "undo": [], "count": 1, **more}


def test_only_waiting_changes_are_called_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    from mtg_gateway import batch

    monkeypatch.setattr(batch, "summary_text", lambda run: "")
    assert "still waiting" not in said(pages._result_body(_run(), "c", still=set()))
    assert "This one is still waiting" in said(pages._result_body(_run(), "c", still={"p1"}))


async def test_a_result_without_an_apply_is_not_headed_applied(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    token, b = await _signed_in(stack)
    try:
        pid = await _propose(stack.h, token, _add("Opt"))
        line = {"proposal_id": pid, "summary": "Add 1 Opt", "deck_name": "Sample", "why": "x"}
        monkeypatch.setattr(stack.gw.decks.batches, "get", lambda sub, bid: _run(not_sent=[line]))
        page = (await b.http.get("/proposals/applied/one")).text
        assert "Not applied" in page.split("</title>")[0] and "This one is still waiting" in said(page)
        stack.gw.decks.reject(SUB, pid, via=pages.REVIEW_PAGE)
        assert "still waiting" not in said((await b.http.get("/proposals/applied/one")).text)
    finally:
        await b.aclose()


async def test_a_press_that_comes_too_soon_is_told(stack: Stack) -> None:
    h = stack.h
    token, b = await _signed_in(stack)
    try:
        pid = await _propose(h, token, _add("Opt"))
        page = (await b.http.get(f"/proposals/{pid}")).text
        shown = re.search(r"name='shown' value='([^']*)'", page).group(1)
        form = {"csrf": await b.csrf("/proposals"), "shown": shown, "version": "1"}
        for action in ("apply", "reject"):
            r = await b.http.post(f"/proposals/{pid}", data={**form, "action": action})
            assert "the press came too soon" in said((await b.http.get(r.headers["location"])).text)
            assert h.db.get_proposal(pid, SUB)["state"] == "pending"
        old = form_stamp(h.settings.session_secret, f"proposal:{SUB}:{pid}", now=time.time() - 10**6)
        r = await b.http.post(f"/proposals/{pid}", data={**form, "shown": old, "action": "apply"})
        assert "open for too long" in said((await b.http.get(r.headers["location"])).text)
        await stack.gw.decks.apply(SUB, pid, via="review_page")
        r = await b.http.post("/proposals/undo", data=await undo_fields(stack, b, pid))
        assert r.status_code == 200 and "the press came too soon" in said(r.text)
        assert "id='undo-confirm'" in r.text and h.db.get_proposal(pid, SUB)["state"] == "applied"
    finally:
        await b.aclose()


def test_undo_lines_leave_out_a_missing_category() -> None:
    lines = pages.undo_lines(
        [
            {"kind": "remove", "name": "Opt", "qty": 1},
            {"kind": "add", "name": "Ponder", "qty": 2},
            {"kind": "add", "name": "Duress", "qty": 1, "category": "Hand"},
        ]
    )
    assert lines == [
        "Take out 1 copy of Opt",
        "Put back 2 copies of Ponder",
        "Put back 1 copy of Duress in Hand",
    ]


@pytest.mark.parametrize("ends", ["applied", "rejected"])
async def test_apply_says_applied_only_once_it_is(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, ends: str
) -> None:
    h, d = stack.h, stack.gw.decks
    token, b = await _signed_in(stack)
    try:
        pid = await _propose(h, token, _add("Opt"))
        page = (await b.http.get(f"/proposals/{pid}")).text
        form = next(f for f in re.findall(r"<form.*?</form>", page, re.S) if "value='apply'" in f)
        fields = dict(re.findall(r"name='([a-zA-Z_0-9-]+)' value='([^']*)'", form))
        fields |= {
            "version": "1",
            "action": "apply",
            "shown": aged_stamp(h.settings, f"proposal:{SUB}:{pid}"),
        }
        monkeypatch.setattr(decks_mod, "BROWSER_APPLY_WAIT_SECONDS", 0)
        held, slow = asyncio.Event(), d._apply_slotted

        async def waits(*a: Any, **k: Any) -> Any:
            await held.wait()
            return await slow(*a, **k)

        monkeypatch.setattr(d, "_apply_slotted", waits)
        r = await b.http.post(f"/proposals/{pid}", data=fields)
        where = r.headers["location"]
        first = (await b.http.get(where)).text
        assert "Applied." not in said(first) and "Applying." in said(first) and "data-applied-live" in first
        if ends == "rejected":
            d.reject(SUB, pid, via="review_page")
        held.set()
        await poll_state(h.db, pid, ends)
        after = said((await b.http.get(f"/proposals/{pid}?ok=applied")).text)
        assert ("Applied." in after) == (ends == "applied"), after[:400]
    finally:
        await b.aclose()


async def poll_state(db: Any, pid: str, state: str) -> None:
    for _ in range(200):
        if db.get_proposal(pid, SUB)["state"] == state:
            return
        await asyncio.sleep(0.02)
    raise AssertionError(db.get_proposal(pid, SUB)["state"])


async def _details(h: Any, token: str, details: dict[str, Any]) -> str:
    out = structured(await call(h, token, "propose_deck_details", {"deck_id": "42", "details": details}))
    return str(out["proposal_id"])


async def test_undo_of_a_name_and_tags_says_what_stays(stack: Stack) -> None:
    h, d = stack.h, stack.gw.decks
    token, b = await _signed_in(stack)
    try:
        pid = await _details(h, token, {"add_tags": ["budget"], "name": "New"})
        await d.apply(SUB, pid, via="review_page")
        fields = await undo_fields(stack, b, pid)
        look = await b.http.post("/proposals/undo", data={**fields, "action": "preview"})
        assert "put back a deck&#x27;s folder, tags or cover" in look.text.replace(
            "'s folder", "&#x27;s folder"
        )
        fields["shown"] = aged_stamp(h.settings, f"undo:{SUB}:{fields['snapshot']}")
        r = await b.http.post("/proposals/undo", data={**fields, "back": "/decks/42"})
        text = said((await b.http.get(r.headers["location"])).text)
        assert "but not its folder, tags or cover." in text
    finally:
        await b.aclose()


async def test_a_change_undo_can_put_nothing_back_of_offers_none(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, d = stack.h, stack.gw.decks
    token, b = await _signed_in(stack)
    try:
        pid = await _details(h, token, {"add_tags": ["budget"]})
        await d.apply(SUB, pid, via="review_page")
        for page in (f"/proposals/{pid}", "/proposals?show=all"):
            text = (await b.http.get(page)).text
            assert pid in text and "action='/proposals/undo'" not in text, page
        offer = {"snapshot_id": "s", "applied": [pid], "after_at": 0, "deck_name": "Sample"}
        monkeypatch.setattr(d.batches, "get", lambda sub, bid: _run(undo=[offer]))
        assert "action='/proposals/undo'" not in (await b.http.get("/proposals/applied/one")).text
    finally:
        await b.aclose()


async def test_undo_sent_twice_leaves_no_second_change_waiting(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, d = stack.h, stack.gw.decks
    token, b = await _signed_in(stack)
    try:
        pid = await _propose(h, token, _add("Opt"))
        await d.apply(SUB, pid, via="review_page")
        fields = await undo_fields(stack, b, pid)
        fields["shown"] = aged_stamp(h.settings, f"undo:{SUB}:{fields['snapshot']}")
        both = await asyncio.gather(*(b.http.post("/proposals/undo", data=fields) for _ in range(2)))
        assert [r.status_code for r in both] == [303, 303]
        assert both[0].headers["location"] == both[1].headers["location"]
        later = await b.http.post("/proposals/undo", data=fields)
        assert later.headers.get("location") == both[0].headers["location"]
        assert not [p for p in h.db.list_proposals(SUB) if p["state"] == "pending"]
    finally:
        await b.aclose()


async def test_words_about_assistants_come_from_what_is_stored(stack: Stack) -> None:
    _token, b = await _signed_in(stack)
    try:
        h = stack.h
        h.db.set_approval_mode(SUB, "semi")
        text = said((await b.http.get("/account/assistants/default?ok=mode_manual")).text)
        assert "asks you every time" not in text.split("Default for new assistants")[0].lower()
        csrf = await b.csrf("/account/assistants")
        first, again = [
            (await b.http.post("/account/assistants", data={"csrf": csrf, "action": "disconnect_all"}))
            for _ in range(2)
        ]
        assert first.headers["location"].endswith("ok=disconnected_all")
        text = said((await b.http.get(again.headers["location"])).text)
        assert "Nothing was connected any more, so nothing was changed." in text
        first, again = [
            (await b.http.post("/account", data={"csrf": csrf, "action": "unlink"})) for _ in range(2)
        ]
        assert first.headers["location"].endswith("ok=unlinked")
        text = said((await b.http.get(again.headers["location"])).text)
        assert "Archidekt was not linked any more, so nothing was changed." in text
    finally:
        await b.aclose()


async def test_a_second_apply_of_a_choice_says_it_no_longer_waits(stack: Stack) -> None:
    h, d = stack.h, stack.gw.decks
    token, b = await _signed_in(stack)
    try:
        picks = [await _propose(h, token, _add(name)) for name in ("Opt", "Delver of Secrets")]
        csrf = await b.csrf("/proposals")
        fields = {"csrf": csrf, "action": "apply", "picks": ",".join(picks), "back": "/proposals"}
        fields |= {f"v_{p}": "1" for p in picks}
        for p in picks:
            await d.apply(SUB, p, via="review_page")
        r = await b.http.post("/proposals/apply", data=fields)
        text = said((await b.http.get(r.headers["location"])).text)
        assert "Nothing was sent: what you chose is no longer waiting." in text, r.headers["location"]
        assert "could not be applied" not in text
    finally:
        await b.aclose()


async def test_a_change_whose_time_ran_out_is_not_called_waiting(stack: Stack) -> None:
    token, b = await _signed_in(stack)
    try:
        pid = await _propose(stack.h, token, _add("Opt"))
        run = _run(not_sent=[{"proposal_id": pid}])
        assert pages._still_waiting(stack.h.db, SUB, run) == {pid}
        with stack.h.db.tx() as c:
            c.execute("UPDATE proposals SET expires_at = 1 WHERE id = ?", (pid,))
        assert pages._still_waiting(stack.h.db, SUB, run) == set()
    finally:
        await b.aclose()


@pytest.mark.parametrize(
    "known", [{"deck_written": True}, {"answer_lost": True}, {"error": "verify_mismatch"}]
)
def test_a_change_that_may_have_landed_is_not_told_as_nothing_changed(known: dict[str, Any]) -> None:
    step = pages._page_step({"state": "failed", "kind": "cards", "result": {"detail": "No answer.", **known}})
    assert "Nothing was changed" not in step
    assert "may have reached" in step and "Check the deck before making it again" in step
    clean = pages._page_step({"state": "failed", "kind": "cards", "result": {"detail": "No answer."}})
    assert "Nothing was changed on Archidekt" in clean


async def test_an_app_sign_in_ends_when_the_members_data_was_deleted_meanwhile(harness: Harness) -> None:
    made = harness
    verifier, challenge = pair()
    async with client(made) as browser, client(made) as app:
        code = code_from(await browser_leg(made, browser, challenge))
        sub = made.idp.user["sub"]
        made.db.delete_member_data(sub)
        done = await app.post("/login/app", data={"code": code, "verifier": verifier}, headers=APP_UA)
        assert done.status_code == 400 and "Sign-in failed" in done.text
        assert made.db.get_user(sub) is None
