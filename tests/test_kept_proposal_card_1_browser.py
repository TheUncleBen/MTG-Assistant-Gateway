from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from mtg_gateway import decks
from mtg_gateway.approve import APPROVAL_META_KEY
from mtg_gateway.pages import card_summary

from .test_card_browser import PROPOSAL, _calls, _confirms, _open
from .test_consent_browser import _chromium_or_skip, _launch
from .waits import expect, poll, redrawn, settled, sized

pytest.importorskip("playwright")

CODE = {APPROVAL_META_KEY: "code-123"}
APPLIED = {**PROPOSAL, "state": "applied", "result": {"deck_url": "https://archidekt.com/decks/42"}}
ASK_AGAIN = "Ask the assistant for a new proposal"


@pytest.fixture(scope="module")
def browser() -> Iterator[Any]:
    from playwright.sync_api import sync_playwright

    exe = _chromium_or_skip()
    with sync_playwright() as p:
        running = _launch(p, exe)
        yield running
        running.close()


@pytest.fixture
def page(browser: Any) -> Iterator[Any]:
    tab = browser.new_page(viewport={"width": 900, "height": 1400})
    errors: list[str] = []
    tab.on("pageerror", lambda e: errors.append(str(e)))
    yield tab
    tab.close()
    assert not errors, errors


def _given(**more: object) -> dict:
    return {"structuredContent": {**PROPOSAL, **more}, "_meta": CODE}


def _drawn(page: Any, result: dict, **more: Any) -> Any:
    card = _open(page, result, arm_ms=0, **more)
    card.locator("#title").wait_for()
    settled(page.frames[1])
    return card


def _narrow(page: Any, width: int, text: str = "100%") -> None:
    page.evaluate("w => { document.getElementById('f').style.width = w + 'px'; }", width)
    page.frames[1].evaluate(sized("s => { document.documentElement.style.fontSize = s; }"), text)
    page.frames[1].evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")


def _reads(page: Any) -> int:
    return len([m for m in _calls(page, "tools/call") if m["params"]["name"] == "get_proposal"])


def _turn(page: Any) -> None:
    for _ in range(3):
        page.frames[1].evaluate("() => 0")
        page.evaluate("() => 0")


def _text_box(page: Any, selector: str) -> dict:
    return page.frames[1].evaluate(
        "s => { const r = document.createRange(); r.selectNodeContents(document.querySelector(s));"
        " const b = r.getBoundingClientRect();"
        " return {left: b.left, right: b.right, top: b.top, bottom: b.bottom}; }",
        selector,
    )


def test_a_long_change_text_wraps_and_stays_inside_the_narrow_row(page: Any) -> None:
    rows = [
        {
            "kind": "category",
            "name": "Counterspell",
            "before": "Instants kept for later",
            "after": "Maybeboard of things to try on another long evening",
        }
    ]
    card = _drawn(page, _given(rows=rows))
    _narrow(page, 320)
    row = card.locator("ul.changes li:not(.group)").bounding_box()
    text = _text_box(page, "ul.changes li:not(.group) .qty")
    inside = card.locator("ul.changes li:not(.group)").evaluate("e => e.getBoundingClientRect().right")
    assert text["right"] <= inside and card.locator(".qty").bounding_box()["height"] > 24, (row, text)


def test_a_long_count_change_wraps_beside_the_name_without_covering_it(page: Any) -> None:
    rows = [{"kind": "change", "name": "Snow-Covered Forest", "before": 1, "after": 100}]
    _drawn(page, _given(rows=rows))
    _narrow(page, 320, "200%")
    name = _text_box(page, "ul.changes li.add .name")
    qty = _text_box(page, "ul.changes li.add .qty")
    assert name["right"] <= qty["left"] or name["bottom"] <= qty["top"] + 1, (name, qty)


def test_the_open_link_sits_at_the_right_of_its_row_as_the_buttons_do(page: Any) -> None:
    card = _drawn(page, {"structuredContent": APPLIED})
    row = card.locator("#open-row").bounding_box()
    link = card.locator("#open-row a.link").bounding_box()
    assert abs(link["x"] + link["width"] - row["x"] - row["width"]) < 2, (link, row)


@pytest.mark.parametrize("wide", [False, True])
def test_while_the_change_waits_the_open_link_shares_the_buttons_row_where_all_fit(
    page: Any, wide: bool
) -> None:
    _drawn(page, _given())
    page.evaluate("w => { document.querySelector('iframe').style.width = w }", "860px" if wide else "412px")
    redrawn(page)
    settled(page.frames[1])
    row, link, reject, apply = page.frames[1].evaluate(
        "() => ['#actions', '#actions a.link', '#reject', '#approve']"
        ".map((s) => document.querySelector(s).getBoundingClientRect().toJSON())"
    )
    assert abs(apply["x"] + apply["width"] - row["x"] - row["width"]) < 2, (apply, row)
    assert abs(reject["y"] - apply["y"]) < 2 and abs(reject["width"] - apply["width"]) < 1, (reject, apply)
    assert reject["x"] + reject["width"] < apply["x"], (reject, apply)
    if wide:
        assert abs(link["y"] - apply["y"]) < 2 and abs(link["width"] - apply["width"]) < 1, (link, apply)
        assert link["x"] + link["width"] < reject["x"], (link, reject)
    else:
        assert link["y"] >= apply["y"] + apply["height"], (link, apply)
        assert abs(link["width"] - row["width"]) < 2, (link, row)


@pytest.mark.parametrize("kind", decks.UNDO_KINDS)
def test_undo_is_offered_on_the_card_for_every_kind_the_gateway_can_undo(page: Any, kind: str) -> None:
    applied = {**APPLIED, "kind": kind, "snapshot_id": 7}
    card = _drawn(page, _given(kind=kind), confirm_reply=applied)
    card.locator("#approve:enabled").click()
    expect(card.locator("#state")).to_contain_text("Applied")
    expect(card.locator("#undo")).to_be_visible()


@pytest.mark.parametrize("kind", ["category", "finish", "printing", "label", "mana_value", "commander"])
def test_changes_of_one_kind_are_counted_in_the_review_pages_words(page: Any, kind: str) -> None:
    rows = [{"kind": kind, "name": f"Card {i}", "before": "a", "after": "b"} for i in range(2)]
    words = card_summary({**PROPOSAL, "rows": rows})
    card = _drawn(page, _given(rows=rows, card_summary=words))
    assert words and card.locator("#summary").inner_text().replace("\xa0", " ") == words
    assert card.locator("li.group").count() == 1


@pytest.mark.parametrize("mark", [{"formatting_lost": True}, {"after_doc": {"ops": []}}])
def test_a_change_to_formatted_text_says_so_only_while_the_review_page_must_approve_it(
    page: Any, mark: dict
) -> None:
    def note(**more: object) -> str:
        row = {"kind": "action", "label": "Description", "after_text": "New words", **more}
        card = _drawn(page, _given(rows=[row], assistant_may_apply=False, writes_enabled=True))
        return card.locator("#note").inner_text().replace("\xa0", " ").strip()

    assert note() == ""
    said = note(**mark)
    assert "approve it there" in said and "formatting" in said, said


def test_a_refusal_that_wants_a_press_shows_the_change_and_its_buttons(page: Any) -> None:
    held = {"ok": False, "error": "browser_required", "message": "Needs the member's press."}
    card = _drawn(page, {**_given(**held), "isError": True}, get_reply="refuse")
    expect(card.locator("#approve")).to_be_visible()
    assert card.locator("ul.changes li:not(.group)").count() == 3
    other = _drawn(page, {**_given(**{**held, "error": "not_found"}), "isError": True})
    assert other.locator("#approve").count() == 0 and other.locator("ul.changes li").count() == 0


SHOW_AGAIN = "() => document.dispatchEvent(new Event('visibilitychange'))"


@pytest.mark.parametrize(("state", "watched"), [("pending", True), ("rejected", False), ("applied", False)])
def test_a_card_with_nothing_left_to_happen_stops_reading_the_change(
    page: Any, state: str, watched: bool
) -> None:
    _drawn(page, _given(state=state))
    poll(page, lambda: _reads(page) == int(watched))
    _turn(page)
    before = _reads(page)
    page.frames[1].evaluate(SHOW_AGAIN)
    _turn(page)
    assert _reads(page) - before == int(watched)


@pytest.mark.parametrize(("left", "read"), [(3600, 1), (-3600, 0)])
def test_a_replaced_change_is_still_read_until_it_expires(page: Any, left: int, read: int) -> None:
    import time

    result = _given(state="replaced", expires_at=int(time.time()) + left)
    _drawn(page, result)
    _turn(page)
    assert _reads(page) == read


@pytest.mark.parametrize(
    ("detail", "invited"),
    [
        ("Archidekt refused the card", True),
        ("It may have reached Archidekt", False),
        ("Use the new proposal p-2", False),
    ],
)
def test_a_failed_apply_never_invites_a_second_ask_the_reason_already_covers(
    page: Any, detail: str, invited: bool
) -> None:
    failed = {"ok": False, "error": "apply_failed", "message": detail, "state": "failed"}
    card = _drawn(page, _given(), confirm_reply=failed)
    card.locator("#approve:enabled").click()
    expect(card.locator("#status.err")).to_contain_text("review page")
    assert (ASK_AGAIN in card.locator("#status").inner_text().replace("\xa0", " ")) is invited


def _refused_reads(page: Any) -> Any:
    page.clock.install()
    card = _open(page, _given(), get_reply="refuse", arm_ms=0)
    poll_reads(page, 1)
    return card


def poll_reads(page: Any, count: int) -> None:
    for _ in range(200):
        if _reads(page) >= count:
            break
        page.evaluate("() => 0")
    assert _reads(page) == count
    _turn(page)


def test_failed_reads_are_retried_after_waits_that_double(page: Any) -> None:
    _refused_reads(page)
    for count, wait in enumerate((2000, 4000, 8000), start=2):
        page.clock.run_for(wait - 500)
        _turn(page)
        assert _reads(page) == count - 1, wait
        page.clock.run_for(600)
        poll_reads(page, count)


def test_only_several_failed_reads_make_the_card_say_it_cannot_check(page: Any) -> None:
    card = _refused_reads(page)
    said = [card.locator("#status").inner_text()]
    for count, wait in ((2, 2100), (3, 4100)):
        page.clock.run_for(wait)
        poll_reads(page, count)
        said.append(card.locator("#status").inner_text().replace("\xa0", " "))
    assert said[:2] == ["", ""] and "can't check" in said[2], said


def test_an_apply_stopped_before_any_change_can_be_approved_again_from_the_card(page: Any) -> None:
    applying = {**PROPOSAL, "state": "applying"}
    page.clock.install()
    card = _open(page, _given(), confirm_reply=applying, arm_ms=0)
    card.locator("#title").wait_for()
    poll_reads(page, 1)
    page.clock.run_for(100)
    card.locator("#approve:enabled").click()
    expect(card.locator("#state")).to_contain_text("Applying")
    page.clock.run_for(6000)
    expect(card.locator("#state")).to_contain_text("Waiting")
    page.clock.run_for(100)
    card.locator("#approve:enabled").click()
    page.clock.run_for(100)
    poll(page, lambda: len(_confirms(page)) == 2)
    assert _confirms(page)[1]["params"]["arguments"]["approval"] == "code-123"


def test_a_card_name_with_markup_is_shown_as_written_and_never_drawn(page: Any) -> None:
    name = "<img src=x> <b>Bolt</b>"
    card = _drawn(page, _given(rows=[{"kind": "add", "name": name, "qty": 1}]))
    shown = card.locator("ul.changes .name")
    assert shown.inner_text().replace("\xa0", " ") == f"Add 1 {name}"
    assert shown.locator("img, b").count() == 0
