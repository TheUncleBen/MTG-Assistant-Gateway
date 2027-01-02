from __future__ import annotations

import json

import pytest

from mtg_gateway import cardsearch_view
from mtg_gateway.approve import APPROVAL_META_KEY, APPROVAL_SET_META_KEY, APPROVALS_META_KEY, card_html
from mtg_gateway.cards import card_html as cards_html

from .test_cards_browser import PNG
from .test_consent_browser import _chromium_or_skip, _launch
from .test_track_a_cards_browser import DONE, WAITING, WAITING_META, _line, _open
from .waits import frame

pytest.importorskip("playwright")

UID = "11111111-1111-1111-1111-111111111111"
SCRYFALL = {
    "object": "card",
    "name": "Aesi",
    "mana_cost": "{4}{G}{U}",
    "type_line": "Legendary Creature",
    "oracle_text": "{T}: Add {G} or {2/B}{W/U}. ({10}{B/P})",
}
DECK = {
    "ok": True,
    "name": "Sample Deck",
    "owner": "alice",
    "card_count": 64,
    "format_label": "Commander",
    "color_identity": ["G", "U"],
    "curve": {"1": 3, "2": 5},
    "url": "https://archidekt.com/decks/42",
    "categories": [
        {
            "name": "Ramp",
            "count": 33,
            "in_deck": True,
            "cards": [
                {"qty": 1, "name": "Aesi", "uid": UID, "mana": "{4}{G}{U}", "type": "Creature", "set": "cmr"},
                {"qty": 31, "name": "Forest", "type": "Land"},
                {"qty": 1, "name": "Sol Ring", "mana": "{1}", "type": "Artifact"},
            ],
        },
        {
            "name": "Draw",
            "count": 31,
            "in_deck": True,
            "cards": [{"qty": 1, "name": f"Card {n:02d}", "type": "Sorcery"} for n in range(31)],
        },
    ],
}


@pytest.fixture()
def chat():
    from playwright.sync_api import sync_playwright

    exe = _chromium_or_skip()
    with sync_playwright() as p:
        browser = _launch(p, exe)

        def show(html, result, replies=None, width=744, size=None, dark=False, pictures=False):
            page = browser.new_page(viewport={"width": width, "height": 900})
            page.route(
                "https://api.scryfall.com/**",
                lambda r: (
                    r.fulfill(json=SCRYFALL, headers={"access-control-allow-origin": "*"})
                    if "format=image" not in r.request.url
                    else r.fulfill(content_type="image/png", body=PNG)
                    if pictures
                    else r.abort()
                ),
            )
            if pictures:
                page.route(
                    "https://cards.scryfall.io/**", lambda r: r.fulfill(content_type="image/png", body=PNG)
                )
            if size:
                html = html.replace("<style>", f"<style>html{{font-size:{size}%}}", 1)
            card = _open(page, html, result, replies or {}, "dark" if dark else "light")
            card.locator("h1").first.wait_for()
            return page, card

        yield show
        browser.close()


def _deck(chat, **kw):
    page, card = chat(
        cards_html("deck-card"),
        {"structuredContent": {"ok": True, "name": "Sample Deck"}, "_meta": {"mtg/card": {"deck": DECK}}},
        **kw,
    )
    card.locator(".cardrow").first.wait_for()
    return page, card


def _said(loc) -> str:
    return loc.inner_text().replace("\xa0", " ")


def _focused(card) -> str:
    return card.locator("body").evaluate(
        "() => { const e = document.activeElement; return e === document.body ? 'body' : "
        "(e.getAttribute('aria-label') || e.textContent).replace(/\\u00a0/g, ' ').trim(); }"
    )


def _press(page, card, loc, key="Enter") -> str:
    loc.focus()
    page.keyboard.press(key)
    frame(page)
    frame(page)
    return _focused(card)


def test_mana_is_drawn_as_discs_with_a_name_in_the_row_the_card_view_and_the_rules(chat) -> None:
    page, card = _deck(chat)
    row = card.locator(".cardrow").first
    assert "{" not in row.inner_text()
    pips = row.locator(".pips")
    assert pips.get_attribute("aria-label") == "4, green, blue" and pips.get_attribute("role") == "img"
    assert pips.locator("span").all_inner_texts() == ["4", "G", "U"]
    row.click()
    card.locator("#dtext .pips").first.wait_for()
    assert "{" not in card.locator("#detail").inner_text()
    names = card.locator("#detail .pips").evaluate_all("n => n.map(e => e.getAttribute('aria-label'))")
    assert names == [
        "4, green, blue",
        "4, green, blue",
        "tap",
        "green",
        "2 or black, white or blue",
        "10, black or Phyrexian",
    ]
    assert _said(card.locator("#dtext .mana").nth(1)).endswith(":")
    card.locator("#back").click()
    row.click()
    assert "{" not in card.locator("#dtext").inner_text()


def test_the_button_for_the_whole_list_counts_copies(chat) -> None:
    _page, card = _deck(chat)
    assert _said(card.locator("#more")) == "Show all 64 cards"


def test_the_deck_card_keeps_the_keyboard_where_it_was(chat) -> None:
    page, card = _deck(chat)
    assert _press(page, card, card.locator(".row.group").first) == "▸ Ramp33"
    assert _press(page, card, card.locator(".row.group").first) == "▾ Ramp33"
    row = card.locator(".cardrow").nth(2)
    assert _press(page, card, row) == "Back to Sample Deck"
    page.keyboard.press("Enter")
    frame(page)
    frame(page)
    assert _focused(card).startswith("Sol Ring")
    assert _press(page, card, card.locator("#more")).startswith("Card 27")


def test_the_waiting_card_keeps_the_keyboard_after_apply_and_reject(chat) -> None:
    page, card = chat(
        cards_html("waiting-card"),
        {"structuredContent": WAITING, "_meta": WAITING_META},
        {"confirm_proposal": {"ok": True, "proposal_id": "p1", "state": "rejected"}, "confirm_waiting": DONE},
    )
    card.locator("#row-p1 button.danger:not([disabled])").wait_for()
    assert _press(page, card, card.locator("#row-p1 button.danger")) != "body"


def test_compare_keeps_the_keyboard_on_its_chip(chat) -> None:
    page, card = chat(
        cards_html("compare-card"),
        {
            "structuredContent": {
                "ok": True,
                "a": {"name": "One", "owner": "alice"},
                "b": {"name": "Two"},
                "summary": {"cut": 1, "cut_pct": 2, "added": 3, "added_pct": 4, "kept": 90},
                "removed": [{"name": "Opt", "quantity": 1}],
                "added": [{"name": "Ponder", "quantity": 3}],
                "stats_delta": {"priced_cards": 2},
            }
        },
    )
    card.locator("#tabs button").first.wait_for()
    assert _press(page, card, card.locator("#tabs button").nth(1)) == "In B only(3)"
    assert _said(card.locator("#summary")) == (
        "1 card taken out (2% of A), 3 put in (4% of B), basic lands aside."
    )
    assert "Different cards priced" in _said(card.locator("#delta"))
    assert _said(card.locator(".side .s").first).startswith("By alice")


def test_the_waiting_card_says_whose_row_has_no_apply(chat) -> None:
    _page, card = chat(cards_html("waiting-card"), {"structuredContent": WAITING, "_meta": WAITING_META})
    card.locator("#row-p3").wait_for()
    assert _said(card.locator("#note")) == "#3 is from ChatGPT. Apply it on the Proposals page."
    more = {
        **WAITING,
        "waiting": [*WAITING["waiting"], _line("p4", 4, "Add 1 Forest", own=False)],
        "count": 4,
        "other_apps": [{"app": "ChatGPT", "count": 2}],
    }
    _page, card = chat(cards_html("waiting-card"), {"structuredContent": more, "_meta": WAITING_META})
    card.locator("#row-p4").wait_for()
    assert _said(card.locator("#note")) == "2 are from ChatGPT. Apply them on the Proposals page."


def test_the_question_says_which_change_needs_a_look(chat) -> None:
    _page, card = chat(cards_html("waiting-card"), {"structuredContent": WAITING, "_meta": WAITING_META})
    card.locator("#apply-all:not([disabled])").click()
    assert "Needs a look: Island is at 13 now." in _said(card.locator("#order"))


def test_nothing_can_be_pressed_again_while_the_first_run_still_goes(chat) -> None:
    running = {**DONE, "state": "applying", "applied": [], "not_sent": [], "summary": "0 of 2."}
    page, card = chat(
        cards_html("waiting-card").replace("}, 4000);", "}, 40);"),
        {"structuredContent": WAITING, "_meta": WAITING_META},
        {"confirm_waiting": running},
    )
    card.locator("#apply-all:not([disabled])").click()
    card.locator("#go:not([disabled])").click()
    card.locator("#status.err").wait_for()
    page.wait_for_timeout(1200)
    asked = page.evaluate("() => window.log.filter(m => (m.params || {}).name === 'get_apply_result').length")
    assert asked >= 4
    assert card.locator("#apply-all").count() == 0
    assert card.locator("#list button:not([disabled])").count() == 0
    assert card.locator("#actions a.link", has_text="Review all").count() == 1


def test_the_proposal_card_shows_one_main_button_while_it_asks(chat) -> None:
    lines = [
        _line("p1", 1, "Add 1 Opt"),
        _line("p2", 2, "Remove 1 Island", status="needs_look", status_reason="Island is at 13 now."),
    ]
    result = {
        "structuredContent": {
            "ok": True,
            "proposal_id": "p2",
            "state": "pending",
            "kind": "edit",
            "version": 1,
            "writes_enabled": True,
            "deck_id": "42",
            "deck_name": "Sample Deck",
            "review_url": "https://gateway.example.com/proposals/p2",
            "rows": [{"kind": "remove", "name": "Island", "qty": 1}],
            "rows_total": 1,
            "deck_waiting": {
                "earlier": 1,
                "same_app": 2,
                "this_app": "app: Claude (c1)",
                "other_apps": [],
                "lines": lines,
            },
        },
        "_meta": {
            APPROVAL_META_KEY: "code-2",
            APPROVAL_SET_META_KEY: {"ids": ["p1", "p2"], "code": "set", "lines": lines},
            APPROVALS_META_KEY: {"p1": "code-1", "p2": "code-2"},
        },
    }
    _page, card = chat(card_html(), result)
    card.locator("#apply-all:not([disabled])").wait_for()
    assert _said(card.locator("#actions a.link")) == "Open in the app"
    card.locator("#apply-all").click()
    assert card.locator("button.primary:visible").count() == 1
    assert "Needs a look: Island is at 13 now." in _said(card.locator("#also-list"))
    card.locator("#also-actions button", has_text="Cancel").click()
    assert card.locator("#approve").is_visible()
    assert card.locator("body").evaluate("() => document.activeElement.id") == "apply-all"
    card.locator("#apply-all").evaluate(
        "e => { const k = new KeyboardEvent('keydown', {key: 'Enter', repeat: true, bubbles: true,"
        " cancelable: true}); if (e.dispatchEvent(k)) e.click(); }"
    )
    assert card.locator("#also-actions button", has_text="Cancel").count() == 0


def test_the_account_card_names_lists_and_the_binder(chat) -> None:
    _page, card = chat(
        cards_html("account-card"),
        {
            "structuredContent": {
                "ok": True,
                "name": "alice",
                "linked": True,
                "archidekt_username": "alice_w",
                "approval_mode": "semi",
                "writes_enabled": True,
            }
        },
    )
    card.locator("#note").wait_for()
    assert "your binder or your Archidekt lists" in _said(card.locator("#note"))
    looks = card.locator("body").evaluate(
        "() => [...document.querySelectorAll('.badge, .pill')].filter(e => e.getClientRects().length)"
        ".map(e => { const r = e.getBoundingClientRect(), i = e.querySelector('svg').getBoundingClientRect();"
        " return [Math.round(r.height), Math.round(2 * (i.top + i.height / 2 - r.top - r.height / 2))]; })"
    )
    assert len(looks) == 3 and len({h for h, _ in looks}) == 1 and all(abs(d) <= 1 for _, d in looks)
    tops = card.locator(".facts .whole").evaluate_all("n => n.map(e => e.getBoundingClientRect().top)")
    assert len(tops) == 2 and tops[0] == tops[1]


@pytest.mark.parametrize("size", [100, 200])
def test_parts_of_a_card_share_their_edges(chat, size: int) -> None:
    _page, card = _deck(chat, size=size, width=600)
    wide = card.locator("#stat").evaluate(
        "s => [s.querySelector('.curvew').getBoundingClientRect().left - s.getBoundingClientRect().left,"
        " s.querySelector('.curvew').getBoundingClientRect().top"
        " >= s.children[1].getBoundingClientRect().bottom - 1]"
    )
    assert wide == [0, True]
    icon, field = card.locator(".srch").evaluate(
        "s => [s.querySelector('svg').getBoundingClientRect().width,"
        " parseFloat(getComputedStyle(s.querySelector('input')).paddingLeft)]"
    )
    assert 5 <= field - 12 - icon <= 0.5 * 14 * size / 100
    card.locator(".cardrow").first.click()
    gap = card.locator("#detail").evaluate(
        "d => d.querySelector('.body').getBoundingClientRect().left"
        " - document.querySelector('#back').getBoundingClientRect().left"
    )
    assert abs(gap) <= 1


def test_an_empty_button_row_takes_no_room(chat) -> None:
    _page, card = chat(cards_html("printings-card"), {"structuredContent": {"ok": True, "name": "Opt"}})
    assert card.locator("#actions").evaluate("a => getComputedStyle(a).display") == "none"


def test_a_lone_count_has_no_full_stop(chat) -> None:
    _page, card = chat(
        cards_html("scan-card"),
        {"structuredContent": {"ok": True, "name": "Box", "items": [{"name": "Opt", "quantity": 4}]}},
    )
    assert _said(card.locator("#summary")).startswith("4 cards") and not _said(
        card.locator("#summary")
    ).endswith(".")


def test_every_printing_is_counted_as_printings() -> None:
    assert cardsearch_view.count_text(1200, shown=True, prints=True) == "1,200 printings"
    assert cardsearch_view.count_text(1, shown=True, prints=True) == "1 printing"
    assert cardsearch_view.count_text(1, shown=True) == "1 card"


def test_a_category_that_brings_cards_into_the_deck_says_so(chat) -> None:
    rows = [
        {"kind": "category", "name": "Opt", "before": "Maybeboard", "after": "Draw", "enters": 1},
        {"kind": "category", "name": "Sol Ring", "before": "Ramp", "after": "Maybeboard", "leaves": 1},
        {"kind": "category", "name": "Brainstorm", "before": "Ramp", "after": "Draw"},
    ]
    proposal = {
        "ok": True,
        "proposal_id": "p2",
        "state": "pending",
        "kind": "edit",
        "version": 1,
        "writes_enabled": True,
        "deck_id": "42",
        "deck_name": "Sample Deck",
        "review_url": "https://gateway.example.com/proposals/p2",
        "rows": rows,
        "rows_total": 3,
    }
    _page, card = chat(card_html(), {"structuredContent": proposal, "_meta": {APPROVAL_META_KEY: "c"}})
    card.get_by_text("Move into deck").first.wait_for()
    said = _said(card.locator("body"))
    assert "Move into deck 1 Opt\nMaybeboard → Draw (enters the deck)" in said
    assert "Move out of deck 1 Sol Ring\nRamp → Maybeboard (leaves the deck)" in said
    assert said.index("Move into deck") < said.index("Move out of deck") < said.index("Brainstorm")


LONG = ["{W}{W}{U}{U}{B}{B}{R}{R}{G}{G}", "{W/U}{U/B}{B/R}{R/G}{G/W}"]


@pytest.mark.parametrize("cost", LONG)
def test_a_long_cost_stays_inside_the_card(chat, cost: str) -> None:
    deck = json.loads(json.dumps(DECK))
    deck["categories"][0]["cards"][0].update(name="Long Cost", mana=cost)
    _page, card = chat(
        cards_html("deck-card"),
        {"structuredContent": {"ok": True, "name": "Sample Deck"}, "_meta": {"mtg/card": {"deck": deck}}},
        width=360,
        size=200,
    )
    row = card.locator(".cardrow").first
    row.wait_for()
    spill = (
        "e => { const end = e.getBoundingClientRect().right;"
        " return Math.max(...[...e.querySelectorAll('.pips span')]"
        ".map(d => d.getBoundingClientRect().right)) - end; }"
    )
    assert row.evaluate(spill) <= -8
    row.click()
    card.locator("#dcap .pips").wait_for()
    assert card.locator("#dcap").evaluate(spill) <= 0.5
    assert card.locator("html").evaluate("e => e.scrollWidth - e.clientWidth") <= 0


def test_a_change_without_a_second_line_has_even_room(chat) -> None:
    rows = [{"kind": "add", "name": "Sol Ring", "qty": 1, "uid": UID}]
    proposal = {
        "ok": True,
        "proposal_id": "p2",
        "state": "pending",
        "kind": "edit",
        "version": 1,
        "writes_enabled": True,
        "deck_id": "42",
        "deck_name": "Sample Deck",
        "review_url": "https://gateway.example.com/proposals/p2",
        "rows": rows,
        "rows_total": 1,
    }
    _page, card = chat(
        card_html(), {"structuredContent": proposal, "_meta": {APPROVAL_META_KEY: "c"}}, width=360, size=200
    )
    card.locator(".chg.add").first.wait_for()
    room = card.locator(".chg.add").first.evaluate(
        "e => { const b = e.getBoundingClientRect(), "
        "kids = [...e.querySelectorAll('.pic, .act, .name, .qty, .sub')]"
        ".filter(k => k.textContent.trim() || k.matches('.pic')).map(k => k.getBoundingClientRect())"
        ".filter(r => r.height); return [Math.min(...kids.map(r => r.top)) - b.top,"
        " b.bottom - Math.max(...kids.map(r => r.bottom))]; }"
    )
    assert abs(room[0] - room[1]) <= 3, room
