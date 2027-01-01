from __future__ import annotations

import time

import pytest

from mtg_gateway.approve import APPROVAL_META_KEY, CARD_SEQ_META_KEY

from . import test_card_browser as tcb
from .test_card_browser import PROPOSAL, _calls, _confirms, _open
from .test_consent_browser import _chromium_or_skip, _launch

OPEN_CAP = "#status ~ .open-row a.link"
OPEN_WORDS = "Open in the app or browser"

pytest.importorskip("playwright")

NEW_DECK = {
    **PROPOSAL,
    "kind": "create_deck",
    "deck_id": "new",
    "deck_name": "Atraxa",
    "version": 1,
    "card_seq": 1,
    "warnings": ["A Commander deck has 100 cards; this one has 60."],
    "rows": [{"kind": "new_deck", "name": "Atraxa", "format": "commander", "cards": 60, "private": True}]
    + [{"kind": "add", "name": f"Card {i}", "qty": 1} for i in range(7)],
    "rows_total": 61,
    "rows_summary": {
        "adds": 60,
        "removes": 0,
        "others": 1,
        "rows": 61,
        "groups": {"new_deck": 1, "add": 60},
    },
}
WHOLE = {
    **NEW_DECK,
    "rows": NEW_DECK["rows"][:1] + [{"kind": "add", "name": f"Card {i}", "qty": 1} for i in range(60)],
}
WHOLE.pop("rows_total")


def _reads(page) -> list[dict]:
    return [m for m in _calls(page, "tools/call") if m["params"]["name"] == "get_proposal"]


def _browser(p, exe: str):
    return _launch(p, exe)


def test_an_older_card_steps_aside_for_the_newest_and_stops_reading() -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_or_skip()
    with sync_playwright() as p:
        browser = _browser(p, exe)
        try:
            page = browser.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            newer = {**NEW_DECK, "version": 2, "card_seq": 2}
            card = _open(
                page, {"structuredContent": NEW_DECK, "_meta": {APPROVAL_META_KEY: "c1"}}, get_reply=newer
            )
            card.locator("#card.stub").wait_for(timeout=5_000)
            assert "This change was updated; the newest card is below" in card.locator(
                "#status"
            ).inner_text().replace("\xa0", " ")
            assert card.locator("#state").inner_text().replace("\xa0", " ").lower() == "older card"
            assert "replaced" not in card.locator("#state").inner_text().replace("\xa0", " ").lower()
            assert card.locator("#approve").count() == 0 and card.locator("#reject").count() == 0
            assert card.locator("ul.changes li").count() == 0 and card.locator("img").count() == 0
            assert card.locator("#summary").is_hidden()
            page.wait_for_function(
                "() => { const s = window.log.filter(m => m.method === 'ui/notifications/size-changed');"
                " return s.length > 0 && s[s.length - 1].params.height < 200; }"
            )
            heights = [m["params"]["height"] for m in _calls(page, "ui/notifications/size-changed")]
            assert heights and heights[-1] < 200, heights
            n = len(_reads(page))
            page.frames[1].evaluate(
                "() => { Object.defineProperty(document, 'visibilityState',"
                " {value: 'visible', configurable: true});"
                " document.dispatchEvent(new Event('visibilitychange')); }"
            )
            page.evaluate(
                "() => document.getElementById('f').contentWindow.postMessage({jsonrpc: '2.0',"
                " method: 'ui/notifications/tool-result', params: window.toolResult}, '*')"
            )
            page.wait_for_timeout(600)
            assert len(_reads(page)) == n
            assert card.locator("#approve").count() == 0
            assert _confirms(page) == []
            assert _reads(page)[0]["params"]["arguments"] == {
                "proposal_id": "p-1",
                "rows_limit": 8,
                "card_seq": 1,
            }
            assert not errors, errors
        finally:
            browser.close()


def test_the_card_number_comes_in_the_results_meta_and_steps_an_older_card_aside() -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_or_skip()
    plain = {k: v for k, v in NEW_DECK.items() if k != "card_seq"}
    with sync_playwright() as p:
        browser = _browser(p, exe)
        try:
            page = browser.new_page()
            newer = {**plain, "version": 2, "__meta": {CARD_SEQ_META_KEY: 2}}
            card = _open(
                page,
                {"structuredContent": plain, "_meta": {APPROVAL_META_KEY: "c1", CARD_SEQ_META_KEY: 1}},
                get_reply=newer,
            )
            card.locator("#card.stub").wait_for(timeout=5_000)
            assert card.locator("#state").inner_text().replace("\xa0", " ").lower() == "older card"
            assert _reads(page)[0]["params"]["arguments"]["card_seq"] == 1
            same = {**plain, "__meta": {CARD_SEQ_META_KEY: 2, APPROVAL_META_KEY: "c2"}}
            card = _open(
                page,
                {"structuredContent": plain, "_meta": {APPROVAL_META_KEY: "c2", CARD_SEQ_META_KEY: 2}},
                get_reply=same,
            )
            card.locator("#approve:enabled").wait_for(timeout=5_000)
            assert "stub" not in (card.locator("#card").get_attribute("class") or "")
        finally:
            browser.close()


def test_the_same_version_drawn_again_below_says_so_and_the_newest_keeps_its_buttons() -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_or_skip()
    with sync_playwright() as p:
        browser = _browser(p, exe)
        try:
            page = browser.new_page()
            again = {**NEW_DECK, "card_seq": 3}
            card = _open(
                page, {"structuredContent": NEW_DECK, "_meta": {APPROVAL_META_KEY: "c1"}}, get_reply=again
            )
            card.locator("#card.stub").wait_for(timeout=5_000)
            assert "shown again in a newer card below" in card.locator("#status").inner_text().replace(
                "\xa0", " "
            )
            newest = {**NEW_DECK, "card_seq": 3}
            card = _open(
                page, {"structuredContent": newest, "_meta": {APPROVAL_META_KEY: "c3"}}, get_reply=newest
            )
            card.locator("#approve:enabled").wait_for(timeout=5_000)
            assert "stub" not in (card.locator("#card").get_attribute("class") or "")
            old = {k: v for k, v in NEW_DECK.items() if k != "card_seq"}
            card = _open(page, {"structuredContent": old, "_meta": {APPROVAL_META_KEY: "c0"}}, get_reply=old)
            card.locator("#approve:enabled").wait_for(timeout=5_000)
            assert "card_seq" not in _reads(page)[-1]["params"]["arguments"]
            card = _open(
                page, {"structuredContent": old, "_meta": {APPROVAL_META_KEY: "c0"}}, get_reply=again
            )
            card.locator("#card.stub").wait_for(timeout=5_000)
            assert "shown again in a newer card below" in card.locator("#status").inner_text().replace(
                "\xa0", " "
            )
            assert card.locator("#approve").count() == 0
        finally:
            browser.close()


def test_a_decided_proposals_card_is_one_line_without_pictures() -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_or_skip()
    with sync_playwright() as p:
        browser = _browser(p, exe)
        try:
            page = browser.new_page()
            for state, words in (
                ("withdrawn", "withdrew this change"),
                ("rejected", "Already rejected"),
                ("applied", "Already applied"),
                ("expired", "expired"),
            ):
                closed = {**NEW_DECK, "state": state, "closed_at": int(time.time())}
                card = _open(
                    page,
                    {"structuredContent": NEW_DECK, "_meta": {APPROVAL_META_KEY: "c1"}},
                    get_reply=closed,
                )
                card.locator("#card.stub").wait_for(timeout=5_000)
                assert words in card.locator("#status").inner_text().replace("\xa0", " "), state
                assert card.locator("#approve").count() == 0 and card.locator("img").count() == 0, state
                assert card.locator("ul.changes li").count() == 0, state
                assert card.locator(OPEN_CAP, has_text=OPEN_WORDS).count() == 1, state
            applied = {**NEW_DECK, "state": "applied", "closed_at": int(time.time())}
            card = _open(page, {"structuredContent": applied, "_meta": {}}, get_reply=applied)
            card.locator("ul.changes li").first.wait_for(timeout=5_000)
            assert "stub" not in (card.locator("#card").get_attribute("class") or "")
        finally:
            browser.close()


def test_a_read_that_fails_is_tried_again_with_growing_waits(monkeypatch) -> None:
    from playwright.sync_api import sync_playwright

    html = tcb.card_html()
    assert "var RETRY_FIRST_MS = 2000, RETRY_LAST_MS = 60000, RETRY_MAX = 6;" in html
    fast = html.replace(
        "var RETRY_FIRST_MS = 2000, RETRY_LAST_MS = 60000, RETRY_MAX = 6;",
        "var RETRY_FIRST_MS = 150, RETRY_LAST_MS = 60000, RETRY_MAX = 6;",
    )
    monkeypatch.setattr(tcb, "card_html", lambda: fast)
    exe = _chromium_or_skip()
    with sync_playwright() as p:
        browser = _browser(p, exe)
        try:
            page = browser.new_page()
            card = _open(
                page, {"structuredContent": NEW_DECK, "_meta": {APPROVAL_META_KEY: "c1"}}, get_reply="refuse"
            )
            card.locator("#title").wait_for()
            page.wait_for_function(
                "() => window.log.filter(m => m.params && m.params.name === 'get_proposal').length >= 4",
                timeout=8_000,
            )
            assert "can't check for a newer version right now" in card.locator(
                "#status"
            ).inner_text().replace("\xa0", " ")
            page.evaluate("(r) => { window.getReply = r; }", {**NEW_DECK, "version": 2, "card_seq": 2})
            card.locator("#card.stub").wait_for(timeout=8_000)
            page.evaluate("() => { window.getReply = 'refuse'; }")
            n = len(_reads(page))
            page.wait_for_timeout(800)
            assert len(_reads(page)) == n
        finally:
            browser.close()


def test_a_big_proposal_shows_a_few_rows_and_loads_the_rest_on_show_all() -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_or_skip()
    with sync_playwright() as p:
        browser = _browser(p, exe)
        try:
            page = browser.new_page()
            card = _open(
                page, {"structuredContent": NEW_DECK, "_meta": {APPROVAL_META_KEY: "c1"}}, get_reply=NEW_DECK
            )
            card.locator("#more").wait_for()
            summary = card.locator("#summary").inner_text().replace("\xa0", " ")
            assert summary.startswith("Commander deck, 60 cards") and "1 warning" in summary, summary
            assert "100 cards" in card.locator("#note").inner_text().replace("\xa0", " ")
            assert card.locator("ul.changes li:not(.group):not(.more-row)").count() == 6
            assert card.locator("ul.changes img.pic").count() <= 6
            assert card.locator("#more").inner_text().replace("\xa0", " ") == "Show all 61 changes"
            assert card.locator("ul.changes li.group").all_text_contents() == ["Added (60)"]
            page.evaluate("(r) => { window.getReply = r; }", WHOLE)
            card.locator("#more").click()
            card.locator("ul.changes li:not(.group):not(.more-row)").nth(60).wait_for(timeout=5_000)
            whole = [m for m in _reads(page) if "rows_limit" not in m["params"]["arguments"]]
            assert len(whole) == 1 and whole[0]["params"]["arguments"] == {
                "proposal_id": "p-1",
                "card_seq": 1,
            }
            assert card.locator("ul.changes img.pic").count() <= 6
            assert card.locator("#approve").count() == 1
        finally:
            browser.close()


def _counted(changed: int, same: int) -> list[dict]:
    kept = [{"kind": "change", "name": f"Kept {i}", "before": 1, "after": 1} for i in range(same)]
    return [{"kind": "add", "name": f"Card {i}", "qty": 1} for i in range(changed)] + kept


@pytest.mark.parametrize(
    ("sent", "whole", "words", "summary"),
    [
        (_counted(7, 1), _counted(7, 1), "Show all 7 changes", "7 changes"),
        (_counted(6, 1), _counted(6, 1), "Show all", "6 changes"),
        (_counted(5, 2), _counted(5, 2), "Show all", "5 changes"),
        (_counted(7, 1), _counted(57, 4), "Show all 57 changes", "57 changes"),
        (_counted(1, 6), _counted(1, 6), "Show all", "1 change"),
    ],
)
def test_a_count_that_stays_the_same_is_not_one_of_the_changes_to_show(
    sent: list[dict], whole: list[dict], words: str, summary: str
) -> None:
    from playwright.sync_api import sync_playwright

    from mtg_gateway.approve import rows_summary

    exe = _chromium_or_skip()
    short = {**PROPOSAL, "rows": sent, "card_summary": ""}
    if len(sent) < len(whole):
        short |= {"rows_total": len(whole), "rows_summary": rows_summary(whole)}
    refused = {"ok": False, "message": "Not now."}
    with sync_playwright() as p:
        browser = _browser(p, exe)
        try:
            card = _open(browser.new_page(), {"structuredContent": short}, get_reply=refused)
            more = card.locator("#more")
            more.wait_for()
            assert more.inner_text().replace("\xa0", " ") == words
            assert card.locator("#summary").inner_text().replace("\xa0", " ") == summary
            more.click()
            if len(sent) < len(whole):
                card.locator("#more:not([disabled])").wait_for()
                assert more.inner_text().replace("\xa0", " ") == words
            else:
                more.wait_for(state="detached")
        finally:
            browser.close()


def test_reject_sends_the_reason_typed() -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_or_skip()
    with sync_playwright() as p:
        browser = _browser(p, exe)
        try:
            page = browser.new_page()
            rejected = {**NEW_DECK, "state": "rejected", "ok": True}
            card = _open(
                page, {"structuredContent": NEW_DECK, "_meta": {APPROVAL_META_KEY: "c1"}}, rejected, NEW_DECK
            )
            card.locator("#reject:enabled").wait_for(timeout=5_000)
            card.locator("#reject").click()
            card.locator("#reason").fill("keep the Islands")
            card.locator("#reject-go").click()
            page.wait_for_function(
                "() => window.log.some(m => m.params && m.params.name === 'confirm_proposal')", timeout=5_000
            )
            args = _confirms(page)[0]["params"]["arguments"]
            assert args == {
                "proposal_id": "p-1",
                "approval": "c1",
                "decision": "reject",
                "reason": "keep the Islands",
            }
            card.locator("#card.stub").wait_for(timeout=5_000)
        finally:
            browser.close()


_NODES = "() => document.getElementsByTagName('*').length"


def test_a_card_that_steps_aside_keeps_next_to_nothing() -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_or_skip()
    with sync_playwright() as p:
        browser = _browser(p, exe)
        try:
            page = browser.new_page()
            card = _open(
                page, {"structuredContent": NEW_DECK, "_meta": {APPROVAL_META_KEY: "c1"}}, get_reply=NEW_DECK
            )
            card.locator("#more").wait_for()
            page.evaluate("(r) => { window.getReply = r; }", WHOLE)
            card.locator("#more").click()
            card.locator("ul.changes li:not(.group):not(.more-row)").nth(60).wait_for(timeout=5_000)
            frame = page.frames[1]
            full = frame.evaluate(_NODES)
            page.evaluate("(r) => { window.getReply = r; }", {**NEW_DECK, "version": 2, "card_seq": 2})
            frame.evaluate(
                "() => { Object.defineProperty(document, 'visibilityState',"
                " {value: 'visible', configurable: true});"
                " document.dispatchEvent(new Event('visibilitychange')); }"
            )
            card.locator("#card.stub").wait_for(timeout=5_000)
            stub = frame.evaluate(_NODES)
            assert card.locator("ul.changes li").count() == 0 and card.locator("img").count() == 0
            assert (
                card.locator("#summary").inner_text().replace("\xa0", " ") == ""
                and card.locator("#note").inner_text().replace("\xa0", " ") == ""
            )
            assert stub * 4 < full, (stub, full)
        finally:
            browser.close()


def test_the_gateway_refusing_an_older_cards_approve_makes_it_step_aside() -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_or_skip()
    refused = {
        "ok": False,
        "error": "not_newest_card",
        "message": "A newer card for this change is further down the chat, so nothing was sent to "
        "Archidekt from this one. Use the newest card for this change.",
        "state": "pending",
        "version": 1,
    }
    with sync_playwright() as p:
        browser = _browser(p, exe)
        try:
            page = browser.new_page()
            card = _open(
                page, {"structuredContent": NEW_DECK, "_meta": {APPROVAL_META_KEY: "c1"}}, refused, NEW_DECK
            )
            card.locator("#approve:enabled").click()
            card.locator("#card.stub").wait_for(timeout=5_000)
            assert "Use the newest card" in card.locator("#status").inner_text().replace("\xa0", " ")
            assert card.locator("#approve").count() == 0
            assert all(m["params"]["arguments"].get("card_seq") == 1 for m in _reads(page))
        finally:
            browser.close()


def _show_again(page) -> None:
    page.frames[1].evaluate(
        "() => { Object.defineProperty(document, 'visibilityState', {value: 'visible', configurable: true});"
        " document.dispatchEvent(new Event('visibilitychange')); }"
    )


def test_a_change_the_assistant_may_apply_has_apply_now_and_follows_its_state() -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_or_skip()
    auto = {
        **PROPOSAL,
        "assistant_may_apply": True,
        "approval_mode": "semi",
        "risk": "low",
        "risk_reason": "1 row",
    }
    with sync_playwright() as p:
        browser = _browser(p, exe)
        try:
            page = browser.new_page()
            card = _open(
                page, {"structuredContent": auto, "_meta": {APPROVAL_META_KEY: "c1"}}, get_reply=auto
            )
            card.locator("#approve:enabled").wait_for(timeout=5_000)
            assert card.locator("#approve").inner_text().replace("\xa0", " ") == "Apply now"
            assert card.locator("#reject").inner_text().replace("\xa0", " ") == "Reject"
            note = card.locator("#note").inner_text().replace("\xa0", " ")
            assert (
                "Low risk (1 row): your assistant may apply this without asking, or press Apply now." in note
            ), note
            page.evaluate(
                "(r) => { window.getReply = r; }",
                {**auto, "assistant_may_apply": False, "approval_mode": "manual"},
            )
            _show_again(page)
            card.locator("#approve", has_text="Apply").wait_for(timeout=5_000)
            page.evaluate(
                "(r) => { window.getReply = r; }",
                {**auto, "state": "applied", "applied_at": int(time.time())},
            )
            _show_again(page)
            card.locator("#state", has_text="Applied").wait_for(timeout=5_000)
            assert card.locator("#approve").count() == 0 and card.locator("#reject").count() == 0
        finally:
            browser.close()
