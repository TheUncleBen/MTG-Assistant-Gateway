from __future__ import annotations

from collections.abc import Iterator

import pytest

from mtg_gateway.approve import APPROVAL_META_KEY, APPROVAL_SET_META_KEY

from . import test_card_browser as tcb
from .test_card_browser import PROPOSAL, _calls, _confirms
from .test_consent_browser import _chromium_or_skip, _launch

pytest.importorskip("playwright")

CODE = {APPROVAL_META_KEY: "code-1"}
SET_META = {
    APPROVAL_META_KEY: "code-1",
    APPROVAL_SET_META_KEY: {
        "ids": ["p-0", "p-1"],
        "code": "set-code",
        "lines": [
            {"proposal_id": "p-0", "board_no": 1, "summary": "+1 Opt", "status": "held", "status_at": 7},
            {"proposal_id": "p-1", "board_no": 2, "summary": "+1 Sol Ring", "status": ""},
        ],
    },
}
WAITING_TOO = {
    **PROPOSAL,
    "deck_waiting": {
        "earlier": 1,
        "same_app": 2,
        "other_apps": [],
        "left_out": 0,
        "this_left_out": False,
        "review_all_url": "https://mtg.test/proposals#deck-42",
    },
}


@pytest.fixture(scope="module")
def browser() -> Iterator[object]:
    from playwright.sync_api import sync_playwright

    exe = _chromium_or_skip()
    with sync_playwright() as p:
        b = _launch(p, exe)
        try:
            yield b
        finally:
            b.close()


@pytest.fixture
def page(browser) -> Iterator[object]:
    page = browser.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    yield page
    page.close()
    assert not errors, errors


def _draw(page, sc: dict, meta: dict | None = None, **kw):
    card = tcb._open(page, {"structuredContent": sc, "_meta": CODE if meta is None else meta}, **kw)
    card.locator("#title").wait_for()
    return card


def _left(card, selector: str) -> float:
    return card.locator(selector).bounding_box()["x"]


def test_an_account_action_with_a_code_is_approved_on_the_card(page) -> None:
    action = {
        **PROPOSAL,
        "kind": "action",
        "deck_id": "account",
        "rows": [{"kind": "action", "label": "Like", "text": "Like a sample deck"}],
    }
    card = _draw(page, action, confirm_reply={**action, "state": "applied"}, arm_ms=20)
    card.locator("#approve:enabled").click()
    card.locator("#status.ok").wait_for(timeout=5_000)
    assert _confirms(page)[0]["params"]["arguments"]["approval"] == "code-1"


def test_apply_comes_after_reject_at_the_right(page) -> None:
    card = _draw(page, PROPOSAL, arm_ms=20)
    assert _left(card, "#reject") < _left(card, "#approve")


@pytest.mark.parametrize("undone", [False, True], ids=["still-applied", "already-undone"])
def test_an_undone_change_offers_no_more_undo(page, undone: bool) -> None:
    applied = {**PROPOSAL, "state": "applied", "snapshot_id": "s-1", "undone": undone}
    card = _draw(page, applied, {})
    card.locator("#actions").wait_for(state="attached")
    card.locator("#open-row a").wait_for()
    assert card.locator("#actions a, #actions button").count() == (0 if undone else 1)


def test_a_change_another_app_rewrote_says_to_approve_it_on_its_own(page) -> None:
    card = _draw(page, WAITING_TOO)
    plain = card.locator("#also-text").inner_text()
    left = {**WAITING_TOO, "deck_waiting": {**WAITING_TOO["deck_waiting"], "this_left_out": True}}
    card = _draw(page, left)
    told = card.locator("#also-text").inner_text()
    assert plain and told.startswith(plain) and len(told) > len(plain)


def test_apply_all_is_locked_for_a_moment_after_it_is_drawn(page) -> None:
    card = _draw(page, WAITING_TOO, SET_META, arm_ms=60_000)
    assert card.locator("#apply-all").is_disabled()
    card = _draw(page, WAITING_TOO, SET_META, arm_ms=20)
    card.locator("#apply-all:enabled").wait_for(timeout=5_000)


def test_the_apply_all_press_keeps_keyboard_focus_on_the_confirm(page) -> None:
    card = _draw(page, WAITING_TOO, SET_META, arm_ms=20)
    card.locator("#apply-all:enabled").focus()
    card.locator("#apply-all").press("Enter")
    card.locator("#also-list li").first.wait_for()
    assert card.locator("#also").evaluate("e => e.contains(e.ownerDocument.activeElement)")


def test_review_all_and_cancel_come_before_the_apply_all_button(page) -> None:
    card = _draw(page, WAITING_TOO, SET_META, arm_ms=20)
    assert _left(card, "#also-actions a") < _left(card, "#apply-all")
    card.locator("#apply-all:enabled").click()
    card.locator("#also-list li").first.wait_for()
    assert card.locator("#also-actions button").first.get_attribute("id") is None
    assert _left(card, "#also-actions button:not(#apply-all)") < _left(card, "#apply-all")


def test_apply_all_sends_the_statuses_the_member_was_shown(page) -> None:
    card = _draw(page, WAITING_TOO, SET_META, confirm_reply={"ok": False, "message": "No."}, arm_ms=20)
    card.locator("#apply-all:enabled").click()
    card.locator("#also-list li").first.wait_for()
    card.locator("#apply-all:enabled").click()
    card.locator("#status.err").wait_for(timeout=5_000)
    sent = [m for m in _calls(page, "tools/call") if m["params"]["name"] == "confirm_waiting"]
    assert sent[0]["params"]["arguments"]["shown"] == {
        "p-0": {"status": "held", "status_at": 7},
        "p-1": {"status": ""},
    }


def test_a_change_that_now_waits_for_another_is_shown_and_needs_a_second_press(page) -> None:
    applied = {**PROPOSAL, "state": "applied"}
    card = _draw(page, PROPOSAL, confirm_reply=applied, arm_ms=20)
    card.locator("#approve:enabled").wait_for()
    page.wait_for_function("() => window.log.some(m => m.params && m.params.name === 'get_proposal')")
    page.evaluate("(r) => { window.getReply = r; }", {**PROPOSAL, "press_reason": "waits for #7 first"})
    card.locator("#approve").click()
    card.locator("#status.err, #status.ok").wait_for(timeout=5_000)
    assert _confirms(page) == []
    assert "#7" in card.locator("#note").inner_text()
    card.locator("#approve:enabled").click()
    card.locator("#status.ok").wait_for(timeout=5_000)
    assert len(_confirms(page)) == 1


def test_the_public_cards_name_for_itself_carries_no_project_name(page) -> None:
    _draw(page, PROPOSAL)
    name = _calls(page, "ui/initialize")[0]["params"]["appInfo"]["name"]
    assert name and "gateway" not in name.lower() and "mtg" not in name.lower()


def test_a_card_that_stepped_aside_stays_aside_when_the_host_shows_it_again(page) -> None:
    drawn = {**PROPOSAL, "version": 1, "card_seq": 1}
    newer = {**drawn, "version": 2, "card_seq": 2}
    card = tcb._open(page, {"structuredContent": drawn, "_meta": CODE}, get_reply=newer)
    card.locator("#card.stub").wait_for(timeout=5_000)
    before = (card.locator("#state").inner_text(), card.locator("#status").inner_text())
    page.evaluate(
        "() => document.getElementById('f').contentWindow.postMessage({jsonrpc: '2.0',"
        " method: 'ui/notifications/tool-result', params: window.toolResult}, '*')"
    )
    page.evaluate("() => window.teardown()")
    page.wait_for_function("() => window.log.some(m => m.id === 999 && 'result' in m)")
    assert (card.locator("#state").inner_text(), card.locator("#status").inner_text()) == before
    assert card.locator("#approve").count() == 0


def test_a_card_whose_first_read_never_answers_draws_whole_from_its_own_result(page) -> None:
    card = _draw(page, PROPOSAL, get_reply="hold", check_ms=100)
    card.locator("ul.changes li").first.wait_for(timeout=5_000)
    card.locator("#approve").wait_for(timeout=5_000)
    assert page.evaluate("() => window.held.length") == 1
