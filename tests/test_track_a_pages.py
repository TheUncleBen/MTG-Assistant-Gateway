"""Release 0.7.29, approvals and proposals: the Proposals page with checkboxes, the confirm, the
result panel and Undo, the deck page's strip and the Home tile."""

from __future__ import annotations

import re

from .conftest import Stack, aged_stamp
from .test_approval_modes import _set_mode
from .test_decks_and_proxy import Browser, call, linked_user, structured

SUB = "user-1"


async def _propose(h, token: str, changes: list, deck: str = "42", **more: object) -> str:
    p = structured(
        await call(
            h, token, "propose_deck_changes", {"deck_id": deck, "changes": changes, "separate": True, **more}
        )
    )
    assert p["ok"], p
    return p["proposal_id"]


def _add(name: str) -> list[dict]:
    return [{"action": "add", "card_name": name}]


def _qty(ark, name: str) -> int:
    return sum(
        c["quantity"]
        for c in ark.decks[42]["cards"]
        if c["card"]["oracleCard"]["name"].split(" // ")[0] == name
    )


async def _signed_in(stack: Stack) -> tuple[str, Browser]:
    token = await linked_user(stack)
    await _set_mode(stack.h, "manual")
    b = Browser(stack.h)
    await b.login()
    return token, b


async def test_the_list_groups_waiting_changes_by_deck_with_checkboxes(stack: Stack) -> None:
    h, ark = stack.h, stack.ark
    token, b = await _signed_in(stack)
    try:
        one = await _propose(h, token, _add("Opt"))
        await _propose(h, token, [{"action": "set_quantity", "card_name": "Forest", "quantity": 14}])
        new = structured(
            await call(h, token, "propose_new_deck", {"name": "Brew", "decklist_text": "1 Sol Ring"})
        )["proposal_id"]
        forest = next(c for c in ark.decks[42]["cards"] if c["card"]["oracleCard"]["name"] == "Forest")
        forest["quantity"] = 13
        h.app.state.gateway.decks.recheck_waiting(SUB, await h.app.state.gateway.decks.get_deck(SUB, 42))
        page = (await b.http.get("/proposals")).text
        assert "id='deck-42'" in page and "data-all='42'" in page
        assert f"name='pick' value='{one}' data-group='42'" in page
        assert f"name='v_{one}' value='1'" in page
        # the Waiting chip's own word is not repeated on its rows (one line per row since the rows
        # redesign); a status other than waiting still is
        assert not re.search(r"<span class='ui-lbl orange'>(<svg.*?</svg>)?Waiting</span>", page)
        # #2 would now be 13 -> 14
        assert re.search(r"<span class='ui-lbl red'[^>]*>(<svg.*?</svg>)?Needs a look</span>", page)
        assert "Not tied to one of your decks" in page and f"value='{new}' data-group='untied'" in page
        assert "Apply checked" in page and "Reject checked" in page
        assert "/static/proposals.js" in page
    finally:
        await b.aclose()


async def test_reject_from_the_list_rejects_only_the_checked_rows(stack: Stack) -> None:
    h = stack.h
    token, b = await _signed_in(stack)
    try:
        a = await _propose(h, token, _add("Opt"))
        c = await _propose(h, token, _add("Delver of Secrets"))
        csrf = await b.csrf("/proposals")
        # Reject asks first (without the list's script, on a page of its own)
        r = await b.http.post(
            "/proposals/select", data={"csrf": csrf, "action": "reject", "pick": a, "back": "/proposals"}
        )
        assert r.status_code == 200 and "Reject this change?" in r.text, r.text[:500]
        assert "can&#x27;t be brought back" in r.text or "can't be brought back" in r.text
        assert f"name='pick' value='{a}'" in r.text and "name='sure' value='1'" in r.text
        assert h.db.get_proposal(a, SUB)["state"] == "pending"
        r = await b.http.post(
            "/proposals/select",
            data={"csrf": csrf, "action": "reject", "pick": a, "back": "/proposals", "sure": "1"},
        )
        assert r.status_code == 303 and r.headers["location"] == "/proposals?ok=rejected_some"
        assert h.db.get_proposal(a, SUB)["state"] == "rejected"
        assert h.db.get_proposal(c, SUB)["state"] == "pending"
        # nothing checked: nothing is done
        r = await b.http.post("/proposals/select", data={"csrf": csrf, "action": "reject"})
        assert r.headers["location"] == "/proposals?err=none_selected"
        # a forged form without the session's token does nothing
        r = await b.http.post("/proposals/select", data={"csrf": "x", "action": "reject", "pick": c})
        assert r.status_code == 403 and h.db.get_proposal(c, SUB)["state"] == "pending"
    finally:
        await b.aclose()


async def test_apply_confirms_the_order_then_applies_and_offers_undo(stack: Stack) -> None:
    h, ark = stack.h, stack.ark
    token, b = await _signed_in(stack)
    try:
        old = await _propose(h, token, _add("Swamp"))
        a = await _propose(h, token, _add("Opt"))
        c = await _propose(h, token, _add("Delver of Secrets"))
        csrf = await b.csrf("/proposals")
        r = await b.http.post(
            "/proposals/select",
            content=f"csrf={csrf}&action=apply&pick={c}&pick={a}&v_{a}=1&v_{c}=1&back=/proposals",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        assert r.status_code == 200, r.text
        confirm = r.text
        assert "2 changes, 2 card lines in all." in confirm
        assert confirm.index("Add 1 Opt") < confirm.index("Add 1 Delver of Secrets")  # oldest first
        assert "1 older change to this deck stays waiting." in confirm
        assert "Apply 2 changes" in confirm and "action='/proposals/apply'" in confirm
        assert _qty(ark, "Opt") == 0  # the confirm sends nothing
        picks = re.search(r"name='picks' value='([^']+)'", confirm).group(1)
        assert picks == f"{a},{c}"
        vs = {f"v_{a}": "1", f"v_{c}": "1"}  # the versions the confirm carries
        assert f"name='v_{a}' value='1'" in confirm
        # without them, nothing is applied: the change may have been updated since
        r = await b.http.post(
            "/proposals/apply",
            data={"csrf": csrf, "action": "apply", "picks": picks, "shown": "1.x", "back": "/proposals"},
        )
        assert r.headers["location"] == "/proposals?err=changed_some" and _qty(ark, "Opt") == 0
        # a press faster than a person reads is refused (click guard)
        r = await b.http.post(
            "/proposals/apply",
            data={
                **vs,
                "csrf": csrf,
                "action": "apply",
                "picks": picks,
                "shown": "1.x",
                "back": "/proposals",
            },
        )
        # nothing applied; the same confirm again, not "check at least one" (the ticks were kept)
        assert r.status_code == 200 and _qty(ark, "Opt") == 0
        assert "Apply 2 changes" in r.text and f"name='picks' value='{picks}'" in r.text
        assert "Check at least one" not in r.text
        shown = aged_stamp(h.settings, f"select:{SUB}")
        r = await b.http.post(
            "/proposals/apply",
            data={
                **vs,
                "csrf": csrf,
                "action": "apply",
                "picks": picks,
                "shown": shown,
                "back": "/proposals",
            },
        )
        assert r.status_code == 303 and r.headers["location"].startswith("/proposals/applied/"), r.text
        result = (await b.http.get(r.headers["location"])).text
        assert "Applied 2." in result and "Undo on" in result
        assert _qty(ark, "Opt") == 1 and _qty(ark, "Delver of Secrets") == 1
        assert h.db.get_proposal(old, SUB)["state"] == "pending"
        form = dict(re.findall(r"name='(snapshot|applied|after)' value='([^']*)'", result))
        r = await b.http.post("/proposals/undo", data={"csrf": csrf, "action": "preview", **form})
        assert r.status_code == 200 and "Undo puts the deck back" in r.text, r.text
        assert "This also reverts" not in r.text
        seen = re.search(r"name='deck_seen' value='([0-9a-f]{64})'", r.text)
        assert seen, r.text
        shown = aged_stamp(h.settings, f"undo:{SUB}:{form['snapshot']}")
        # only the deck's updated time moved (a backup copy can do that): the same preview, so the
        # Undo would not be refused for it
        ark.decks[42]["updatedAt"] = "2026-10-15T09:00:00Z"
        again = await b.http.post("/proposals/undo", data={"csrf": csrf, "action": "preview", **form})
        assert f"name='deck_seen' value='{seen.group(1)}'" in again.text, again.text
        # the deck's cards changed on Archidekt after the preview: refused, nothing sent
        for c in ark.decks[42]["cards"]:
            if c["card"]["oracleCard"]["name"] == "Opt":
                c["quantity"] = 2
        sent = len(ark.patches)
        r = await b.http.post(
            "/proposals/undo",
            data={"csrf": csrf, "action": "undo", "shown": shown, "deck_seen": seen.group(1), **form},
        )
        assert r.status_code == 409 and "The deck changed after you opened this Undo" in r.text, r.text
        assert "href='/proposals'>Back to Proposals</a>" in r.text
        assert len(ark.patches) == sent and _qty(ark, "Opt") == 2
        # a form without it is refused the same way
        r = await b.http.post(
            "/proposals/undo", data={"csrf": csrf, "action": "undo", "shown": shown, **form}
        )
        assert r.status_code == 409 and len(ark.patches) == sent
        # looked at again, it goes
        r = await b.http.post("/proposals/undo", data={"csrf": csrf, "action": "preview", **form})
        seen = re.search(r"name='deck_seen' value='([0-9a-f]{64})'", r.text)
        r = await b.http.post(
            "/proposals/undo",
            data={"csrf": csrf, "action": "undo", "shown": shown, "deck_seen": seen.group(1), **form},
        )
        assert r.status_code == 303 and r.headers["location"].endswith("?ok=undone"), r.text
        assert _qty(ark, "Opt") == 0 and _qty(ark, "Delver of Secrets") == 0
    finally:
        await b.aclose()


async def test_the_review_page_sends_the_version_it_showed(stack: Stack) -> None:
    """The review page's Apply carries the version; one amended since is refused."""
    h, ark = stack.h, stack.ark
    token, b = await _signed_in(stack)
    try:
        pid = await _propose(h, token, _add("Opt"))
        url = f"/proposals/{pid}"
        assert "name='version' value='1'" in (await b.http.get(url)).text
        form = await b.review_form(url)
        out = structured(
            await call(
                h,
                token,
                "amend_proposal",
                {"proposal_id": pid, "version": 1, "changes": _add("Delver of Secrets")},
            )
        )
        assert out["ok"], out
        r = await b.http.post(url, data={**form, "action": "apply", "version": "1"})
        assert r.headers["location"] == f"{url}?err=changed", r.headers
        assert _qty(ark, "Delver of Secrets") == 0 and _qty(ark, "Opt") == 0
        r = await b.http.post(url, data={**form, "action": "apply", "version": "2"})
        assert r.headers["location"] == f"{url}?ok=applied"
        page = (await b.http.get(url)).text
        assert "Undo this change" in page
    finally:
        await b.aclose()


async def test_the_deck_page_counts_its_proposals_and_home_counts_the_decks(stack: Stack) -> None:
    """The banner's Proposals pill carries the count of the deck's waiting changes and opens the
    Proposals box (the owner, 2026-10-25: not in your face), which lists them to apply or reject."""
    h = stack.h
    token, b = await _signed_in(stack)
    try:
        page = (await b.http.get("/decks/42")).text
        pill = page.split("<a class='soc prop'")[1].split("</a>")[0]
        assert "class='nb'" not in pill  # nothing waiting: no count
        assert "Nothing is waiting for this deck." in page
        await _propose(h, token, _add("Opt"))
        # one change: the box's tick box names it alone, never "All 1 waiting" (confirmation P-6)
        box = (await b.http.get("/decks/42")).text.split("id='proposals'")[1]
        assert "<span>The 1 waiting</span>" in box and "All 1" not in box
        await _propose(h, token, _add("Delver of Secrets"))
        page = (await b.http.get("/decks/42")).text
        pill = page.split("<a class='soc prop'")[1].split("</a>")[0]
        assert "<b class='nb'>2</b>" in pill and "<span class='sr-only'> waiting</span>" in pill
        assert "class='wstrip'" not in page  # no strip on the page any more
        box = page.split("id='proposals'")[1]
        assert "<span>All 2 waiting</span>" in box and "name='back' value='/decks/42'" in box
        home = (await b.http.get("/")).text
        # Home's Needs you row (0.7.46: in place of the old Proposals tile)
        assert "<b>2 proposals</b> waiting for you" in home
        assert "<span>2 on 1 deck</span><span>oldest 1 min</span><span>next expires in" in home
    finally:
        await b.aclose()


def test_a_row_with_no_recorded_app_has_no_stray_comma() -> None:
    """A change with no recorded app (made before 0.7.29) reads "1 min ago", not ", 1 min ago"."""
    from mtg_gateway import waiting_strip

    line = {"proposal_id": "p1", "summary": "Add 1 Opt", "created_by": "", "created_at": 1000}
    out = waiting_strip.row_html(line, now=1060)
    assert "<span class='by'>1 min ago</span>" in out, out
    line["created_by"] = "browser"
    assert "<span class='by'>you, 1 min ago</span>" in waiting_strip.row_html(line, now=1060)


def test_no_unused_home_tile_line_left_in_the_waiting_strip() -> None:
    # Home's Proposals widget uses home.proposals_line; the old one-line helper went with the old tile.
    from mtg_gateway import waiting_strip

    assert not hasattr(waiting_strip, "waiting_line")


async def test_apply_checked_opens_the_confirm_as_a_box_for_the_lists_script(stack: Stack) -> None:
    """With box=1 (static/proposals.js), /proposals/select answers the confirm as a ui.box: the
    approved wording, the order the changes run in, the same stamped form posting to
    /proposals/apply. Without it the confirm page stays (the no-script fallback)."""
    h = stack.h
    token, b = await _signed_in(stack)
    try:
        a = await _propose(h, token, _add("Opt"))
        c = await _propose(h, token, _add("Delver of Secrets"))
        csrf = await b.csrf("/decks/42")
        r = await b.http.post(
            "/proposals/select",
            content=f"csrf={csrf}&action=apply&box=1&pick={a}&v_{a}=1&back=/decks/42",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        assert r.status_code == 200 and r.headers["content-type"].startswith("application/json"), r.text
        out = r.json()
        assert out["ok"] is True
        box = out["box"]
        assert "class='ui-box mtgbox' id='apply-box' role='dialog'" in box
        assert "<h2 id='apply-box-title'>Apply this change?</h2>" in box
        assert "A snapshot is kept first, so Undo can put the cards back." in box
        assert "<ol class='order'><li><b>#" in box and "Add 1 Opt" in box
        # the confirm page's click guard (clickguard.py, data-tab): the form is a guarded one and
        # Apply starts locked, in the Tab order, with the hint that says how it unlocks
        assert (
            "<form id='apply-f' method='post' action='/proposals/apply' class='guarded' data-tab "
            "data-dwell='800' data-settle='300'>"
        ) in box
        assert "form='apply-f' data-guard aria-disabled='true'>" in box
        assert "class='muted small guard-hint'>On a phone, tap once to unlock, then tap Apply." in box
        assert "name='shown' value='" in box and f"name='v_{a}' value='1'" in box
        assert f"name='picks' value='{a}'" in box and "name='back' value='/decks/42'" in box
        assert "name='action' value='apply' form='apply-f'" in box and ">Apply</button>" in box
        assert "data-cancel" in box  # Cancel
        two = await b.http.post(
            "/proposals/select",
            content=f"csrf={csrf}&action=apply&box=1&pick={a}&pick={c}&v_{a}=1&v_{c}=1&back=/proposals",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        box2 = two.json()["box"]
        assert "Apply 2 changes?</h2>" in box2 and ">Apply 2</button>" in box2
        assert box2.index("Add 1 Opt") < box2.index("Add 1 Delver of Secrets")  # oldest first
        # an expired form: a short answer, nothing applied
        bad = await b.http.post(
            "/proposals/select", data={"csrf": "x", "action": "apply", "box": "1", "pick": a}
        )
        assert bad.status_code == 403 and bad.json() == {
            "ok": False,
            "message": "This form expired. Reload the page.",
        }
        assert h.db.get_proposal(a, SUB)["state"] == "pending"
        # the same post without box=1 is the confirm page, as before
        page = await b.http.post(
            "/proposals/select",
            content=f"csrf={csrf}&action=apply&pick={a}&v_{a}=1&back=/decks/42",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        assert page.status_code == 200 and "<title>Apply these changes?" in page.text
    finally:
        await b.aclose()
