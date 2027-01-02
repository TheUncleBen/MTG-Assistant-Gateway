from __future__ import annotations

import json
from typing import Any

import pytest

from .test_kept_cardsearch_view_browser import _filters, chromium
from .test_kept_cardsearch_view_browser import at as card_search
from .test_row_menus_browser import box
from .waits import expect, poll, redrawn, resize, settled, still

pytest.importorskip("playwright")

__all__ = ["card_search", "chromium"]

RECT = "e => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; }"


ADD = "() => document.querySelector('#cardgrid button.add').click()"


def test_the_deck_list_of_the_add_box_names_formats_by_their_shown_name(card_search) -> None:
    with card_search("/cards?q=zed", 1280) as page:
        page.route(
            "**/api/decks/mine**",
            lambda r: r.fulfill(
                content_type="application/json",
                body=json.dumps(
                    {
                        "ok": True,
                        "decks": [
                            {
                                "id": 42,
                                "name": "Slime",
                                "format_name": "paupercommander",
                                "format_label": "Pauper EDH",
                            }
                        ],
                    }
                ),
            ),
        )
        page.evaluate(ADD)
        page.locator("#ad-deck option[value='42']").wait_for(state="attached")
        assert page.locator("#ad-deck option[value='42']").inner_text() == "Slime · Pauper EDH"


LINES = """es => es.map(e => { const r = document.createRange(); r.selectNodeContents(e);
  return new Set([...r.getClientRects()].map(q => Math.round(q.top))).size; })"""
PIPS = """n => { const m = document.querySelector('#cardgrid .cc .mana'), one = m.firstElementChild;
  while (m.children.length > n) m.lastElementChild.remove();
  while (m.children.length < n) m.appendChild(one.cloneNode(true)); }"""


@pytest.mark.parametrize("width", [560, 760, 920, 1120, 1280])
@pytest.mark.parametrize("signs", [1, 2, 3, 4, 5])
def test_a_cost_stays_on_one_line_beside_or_above_the_menu_dots(card_search, width: int, signs: int) -> None:
    with card_search("/cards?q=zed", width, zoom=200) as page:
        page.evaluate(PIPS, signs)
        for w in (width + 60, width):
            resize(page, {"width": w, "height": 860})
            redrawn(page)
        tile = page.locator("#cardgrid .cc").first
        tops = tile.locator(".mana > *").evaluate_all("es => es.map(e => e.getBoundingClientRect().top)")
        assert len(tops) == signs and max(tops) - min(tops) <= 1, tops

        def beside() -> bool:
            dots, cost, edge = (
                tile.locator(".kebab svg").evaluate(RECT),
                tile.locator(".mana > *").last.evaluate(RECT),
                tile.evaluate(RECT),
            )
            return dots[2] <= edge[2] + 1 and (dots[0] >= cost[2] - 1 or dots[1] >= cost[3] - 1)

        poll(page, beside)


def test_the_add_box_is_the_shared_box(card_search) -> None:
    with card_search("/cards?q=zed", 884) as page:
        page.locator("#cardgrid button.add").first.click()
        b = box(page)
        b.wait_for()
        assert b.locator("h2").inner_text().startswith("Add “Zed")
        assert b.locator(".bx").count() == 1 and page.locator(".close:visible").count() == 0
        look = "e => { const s = getComputedStyle(e); return [s.borderRadius, s.backgroundColor, s.width]; }"
        mine = b.evaluate(look)
        page.locator("#ad-qty").fill("3")
        b.locator(".bx").click()
        b.wait_for(state="detached")
        assert page.evaluate("() => document.activeElement.classList.contains('add')")
        page.evaluate("() => window.MtgBox.open({ title: 'Other', actions: [] })")
        b.wait_for()
        assert b.evaluate(look) == mine


CONFIRM = {
    "ok": True,
    "applied": False,
    "needs_confirm": True,
    "why": "This card is not legal in the format.",
    "proposal_id": "p1",
    "version": "v1",
}


@pytest.mark.parametrize("yes", [True, False])
def test_the_add_box_is_back_after_the_question_before_saving(card_search, yes: bool) -> None:
    with card_search("/cards?q=zed", 884) as page:
        sent: list[dict[str, Any]] = []

        def answer(route) -> None:
            sent.append(json.loads(route.request.post_data or "{}"))
            again = "proposal_id" in sent[-1]
            body = {"ok": True, "applied": True, "warnings": []} if again else CONFIRM
            route.fulfill(content_type="application/json", body=json.dumps(body))

        page.route("**/api/v1/decks/*/edit", answer)
        page.route(
            "**/proposals/**", lambda r: r.fulfill(content_type="application/json", body='{"ok":true}')
        )
        page.route("**/reject**", lambda r: r.fulfill(content_type="application/json", body='{"ok":true}'))
        page.evaluate(ADD)
        page.locator("#ad-deck option[value='42']").wait_for(state="attached")
        page.evaluate("() => { const s = document.getElementById('ad-deck'); s.value = '42'; }")
        page.locator("#ad-qty").fill("3")
        page.locator(".addsheet button[type=submit]").click()
        ask = box(page).filter(has_text="Save anyway?")
        ask.locator("button", has_text="Save anyway" if yes else "Don't save").click()
        if yes:
            expect(page.locator(".cards-toast, .toast").first).to_contain_text("Added")
            expect(page.locator(".mtgbox-scrim")).to_have_count(0)
            assert len(sent) == 2 and sent[1]["proposal_id"] == "p1"
            return
        expect(page.locator(".addsheet .msg")).to_have_text("Nothing was changed.")
        assert page.locator("#ad-qty").input_value() == "3" and len(sent) == 1
        assert page.locator(".addsheet button[type=submit]").is_enabled()


@pytest.mark.parametrize("width", [600, 720, 800])
def test_the_add_box_stands_centred_at_the_usual_width(card_search, width: int) -> None:
    with card_search("/cards?q=zed", width) as page:
        page.locator("#cardgrid button.add").first.click()
        settled(page)
        still(page)
        settled(page)
        still(page)
        left, _, right, bottom = box(page).evaluate(RECT)
        assert abs(left + right - width) <= 2 and round(right - left) == 420 and bottom < 860 - 40


def test_a_second_add_box_is_back_after_the_question_about_the_first(card_search) -> None:
    with card_search("/cards?q=zed", 884) as page:
        waiting: list[Any] = []
        page.route("**/api/v1/decks/*/edit", lambda r: waiting.append(r))
        page.route("**/reject**", lambda r: r.fulfill(content_type="application/json", body='{"ok":true}'))
        add = page.locator("#cardgrid button.add")
        add.nth(0).click()
        page.locator("#ad-deck option[value='42']").wait_for(state="attached")
        page.locator(".addsheet button[type=submit]").click()
        poll(page, lambda: len(waiting) == 1)
        page.keyboard.press("Escape")
        expect(page.locator(".addsheet")).to_have_count(0)
        add.nth(1).click()
        second = box(page).locator("h2").inner_text()
        page.locator("#ad-qty").fill("3")
        waiting[0].fulfill(content_type="application/json", body=json.dumps(CONFIRM))
        box(page).filter(has_text="Save anyway?").locator("button", has_text="Don't save").click()
        expect(page.locator(".addsheet h2")).to_have_text(second)
        assert page.locator("#ad-qty").input_value() == "3"
        assert page.locator(".addsheet button[type=submit]").is_enabled()


def test_a_box_opened_while_the_question_fades_is_the_only_one(card_search) -> None:
    with card_search("/cards?q=zed", 884) as page:
        page.route(
            "**/api/v1/decks/*/edit",
            lambda r: r.fulfill(content_type="application/json", body=json.dumps(CONFIRM)),
        )
        page.route("**/reject**", lambda r: r.fulfill(content_type="application/json", body='{"ok":true}'))
        add = page.locator("#cardgrid button.add")
        add.nth(0).click()
        page.locator("#ad-deck option[value='42']").wait_for(state="attached")
        page.locator(".addsheet button[type=submit]").click()
        box(page).filter(has_text="Save anyway?").wait_for()
        page.evaluate(
            """() => { [...document.querySelectorAll('.mtgbox button')]
              .find(b => b.textContent.includes("Don't save")).click();
              document.querySelectorAll('#cardgrid button.add')[1].click(); }"""
        )
        settled(page)
        assert page.locator(".addsheet").count() == 1
        page.keyboard.press("Escape")
        expect(page.locator(".mtgbox-scrim")).to_have_count(0)


@pytest.mark.parametrize("yes", [True, False])
def test_the_answer_is_sent_also_when_a_link_is_pressed_right_after_it(card_search, yes: bool) -> None:
    with card_search("/cards?q=zed", 884) as page:
        page.emulate_media(reduced_motion="no-preference")
        sent: list[str] = []

        def answer(route) -> None:
            sent.append("add" if route.request.url.endswith("/edit") else "reject")
            route.fulfill(content_type="application/json", body=json.dumps(CONFIRM))

        page.route("**/api/v1/decks/*/edit", answer)
        page.route("**/reject**", answer)
        page.locator("#cardgrid button.add").first.click()
        page.locator("#ad-deck option[value='42']").wait_for(state="attached")
        page.locator(".addsheet button[type=submit]").click()
        box(page).filter(has_text="Save anyway?").wait_for()
        page.evaluate(
            """word => { [...document.querySelectorAll('.mtgbox button')]
              .find(b => b.textContent.includes(word)).click();
              setTimeout(() => { location.href = '/precons'; }, 30); }""",
            "Save anyway" if yes else "Don't save",
        )
        page.wait_for_url("**/precons")
        poll(page, lambda: len(sent) == 2)
        assert sent == ["add", "add" if yes else "reject"]


@pytest.mark.parametrize(("first", "then"), [("Save anyway", "add"), ("Don't save", "reject")])
def test_two_presses_on_the_question_send_one_answer(card_search, first: str, then: str) -> None:
    with card_search("/cards?q=zed", 884) as page:
        page.emulate_media(reduced_motion="no-preference")
        sent: list[str] = []

        def answer(route) -> None:
            sent.append("add" if route.request.url.endswith("/edit") else "reject")
            route.fulfill(
                content_type="application/json", body=json.dumps(CONFIRM if len(sent) == 1 else ADDED)
            )

        page.route("**/api/v1/decks/*/edit", answer)
        page.route("**/reject**", answer)
        page.locator("#cardgrid button.add").first.click()
        page.locator("#ad-deck option[value='42']").wait_for(state="attached")
        page.locator(".addsheet button[type=submit]").click()
        box(page).filter(has_text="Save anyway?").wait_for()
        page.evaluate(
            """word => { const all = [...document.querySelectorAll('.mtgbox .acts button')];
              all.find(b => b.textContent.includes(word)).click();
              setTimeout(() => all.find(b => b.textContent.includes('Save anyway')).click(), 0); }""",
            first,
        )
        page.locator(".mtgbox-scrim.out").wait_for(state="detached")
        settled(page)
        assert sent == ["add", then]


def test_a_field_picked_while_the_question_fades_keeps_the_focus(card_search) -> None:
    with card_search("/cards?q=zed", 884) as page:
        page.emulate_media(reduced_motion="no-preference")
        waiting: list[Any] = []
        page.route("**/api/v1/decks/*/edit", lambda r: waiting.append(r))
        page.route("**/reject**", lambda r: r.fulfill(content_type="application/json", body='{"ok":true}'))
        add, send = page.locator("#cardgrid button.add"), page.locator(".addsheet button[type=submit]")
        add.nth(0).click()
        page.locator("#ad-deck option[value='42']").wait_for(state="attached")
        send.click()
        poll(page, lambda: len(waiting) == 1)
        page.keyboard.press("Escape")
        expect(page.locator(".addsheet")).to_have_count(0)
        add.nth(1).click()
        send.click()
        poll(page, lambda: len(waiting) == 2)
        waiting[0].fulfill(content_type="application/json", body=json.dumps(CONFIRM))
        box(page).filter(has_text="Save anyway?").wait_for()
        waiting[1].fulfill(content_type="application/json", body=json.dumps(ADDED))
        page.locator(".toast", has_text="Added 1").wait_for()
        page.evaluate(
            """() => { [...document.querySelectorAll('.mtgbox button')]
              .find(b => b.textContent.includes("Don't save")).click();
              document.querySelectorAll('#cardgrid button.add')[3].focus(); }"""
        )
        expect(page.locator(".mtgbox-scrim")).to_have_count(0)
        settled(page)
        expect(add.nth(3)).to_be_focused()


ADDED = {"ok": True, "applied": True, "warnings": []}
REFUSED = {"ok": False, "status": 409, "message": "No room."}


@pytest.mark.parametrize("answer", [ADDED, REFUSED, CONFIRM])
@pytest.mark.parametrize("yes", [True, False])
def test_an_answer_that_comes_while_the_question_is_open_reaches_its_box(
    card_search, answer: dict[str, Any], yes: bool
) -> None:
    with card_search("/cards?q=zed", 884) as page:
        waiting: list[Any] = []
        page.route("**/api/v1/decks/*/edit", lambda r: waiting.append(r))
        page.route("**/reject**", lambda r: r.fulfill(content_type="application/json", body='{"ok":true}'))
        add, send = page.locator("#cardgrid button.add"), page.locator(".addsheet button[type=submit]")
        add.nth(0).click()
        page.locator("#ad-deck option[value='42']").wait_for(state="attached")
        send.click()
        poll(page, lambda: len(waiting) == 1)
        page.keyboard.press("Escape")
        expect(page.locator(".addsheet")).to_have_count(0)
        add.nth(1).click()
        second = box(page).locator("h2").inner_text()
        send.click()
        poll(page, lambda: len(waiting) == 2)
        waiting[0].fulfill(content_type="application/json", body=json.dumps(CONFIRM))
        question = box(page).filter(has_text="Save anyway?")
        question.wait_for()
        waiting[1].fulfill(
            status=answer.get("status", 200), content_type="application/json", body=json.dumps(answer)
        )
        if answer is not CONFIRM:
            page.locator(".toast", has_text="No room." if answer is REFUSED else "Added 1").wait_for()
        else:
            redrawn(page)
        question.locator("button", has_text="Save anyway" if yes else "Don't save").click()
        if yes:
            poll(page, lambda: len(waiting) == 3)
        if answer is ADDED:
            expect(page.locator(".addsheet")).to_have_count(0)
            if not yes:
                expect(add.nth(1)).to_be_focused()
            return
        if answer is CONFIRM:
            question.wait_for()
            question.locator("button", has_text="Don't save").click()
        expect(page.locator(".addsheet h2")).to_have_text(second)
        said = "No room." if answer is REFUSED else "Nothing was changed."
        expect(page.locator(".addsheet")).to_contain_text(said)
        assert send.is_enabled() and len(waiting) == (3 if yes else 2)


@pytest.mark.parametrize("width", [320, 412])
def test_from_and_to_stand_under_each_other_at_large_text(card_search, width: int) -> None:
    with card_search("/cards?q=zed", width, zoom=200) as page:
        _filters(page)
        parts = page.locator(".cs-panel .fg.mv .range > *").evaluate_all(f"es => es.map({RECT})")
        assert len(parts) == 3 and parts[0][2] > parts[0][0]
        assert max(p[0] for p in parts) - min(p[0] for p in parts) <= 1, parts
        assert parts[0][3] <= parts[1][1] and parts[1][3] <= parts[2][1], parts


@pytest.mark.parametrize(("zoom", "room"), [(100, 10.5), (200, 35)])
def test_a_section_heading_has_more_room_above_at_large_text(card_search, zoom: int, room: float) -> None:
    with card_search("/cards?q=zed", 884, zoom=zoom) as page:
        tops = page.locator(".cs h3.sub").evaluate_all(
            "es => es.map(e => [parseFloat(getComputedStyle(e).marginTop),"
            " parseFloat(getComputedStyle(document.documentElement).fontSize)])"
        )
        assert tops, "no heading"
        assert all(abs(top - room) <= 0.6 for top, _ in tops), tops


@pytest.mark.parametrize(
    ("width", "zoom", "columns"),
    [(412, 200, 1), (560, 200, 2), (884, 200, 3), (1280, 200, 4), (1280, 100, 6)],
)
def test_add_to_deck_stands_on_one_line_at_large_text(
    card_search, width: int, zoom: int, columns: int
) -> None:
    with card_search("/cards?q=zed", width, zoom=zoom) as page:
        rows = page.locator("#cardgrid .add > span").evaluate_all(LINES)
        grid = page.locator("#cardgrid").evaluate(
            "e => getComputedStyle(e).gridTemplateColumns.split(' ').length"
        )
        assert set(rows) <= ({1, 2} if columns == 1 else {1}) and grid == columns, (rows, grid)
        tile = page.locator("#cardgrid .cc").first
        assert tile.locator(".add").evaluate(RECT)[2] <= tile.evaluate(RECT)[2] + 1


def test_the_three_sizes_stay_different_at_large_text(card_search) -> None:
    with card_search("/cards?q=zed", 1280, zoom=200) as page:
        wide = []
        for size in "sml":
            page.evaluate("s => { document.documentElement.dataset.cardSize = s; }", size)
            redrawn(page)
            tile = page.locator("#cardgrid .cc").first.evaluate(RECT)
            wide.append(tile[2] - tile[0])
        assert wide[0] + 10 < wide[1] and wide[1] + 10 < wide[2], wide


@pytest.mark.parametrize(
    ("width", "size", "columns"), [(600, "s", 2), (600, "m", 2), (673, "l", 2), (884, "m", 3)]
)
def test_two_cards_share_a_row_at_large_text_where_their_buttons_fit(
    card_search, width: int, size: str, columns: int
) -> None:
    with card_search("/cards?q=zed", width, zoom=200) as page:
        page.evaluate("s => { document.documentElement.dataset.cardSize = s; }", size)
        redrawn(page)
        grid = page.locator("#cardgrid").evaluate(
            "e => getComputedStyle(e).gridTemplateColumns.split(' ').length"
        )
        rows = page.locator("#cardgrid .add > span").evaluate_all(LINES)
        assert grid == columns and set(rows) == {1}, (grid, rows)


@pytest.mark.parametrize("width", [320, 412, 600, 884, 1280])
def test_a_picture_keeps_its_size_when_the_text_grows(card_search, width: int) -> None:
    seen = []
    for zoom in (100, 200):
        with card_search("/cards?q=zed", width, zoom=zoom) as page:
            wide = []
            for size in "sml":
                page.evaluate("s => { document.documentElement.dataset.cardSize = s; }", size)
                redrawn(page)
                card = page.locator("#cardgrid .pic").first.evaluate(RECT)
                wide.append(card[2] - card[0])
            seen.append(wide)
    assert all(abs(a - b) <= 1 for a, b in zip(*seen, strict=True)), seen


def test_the_menu_button_of_a_doubled_name_says_it_once(card_search) -> None:
    with card_search("/cards?q=zed", 884) as page:
        page.evaluate(
            """() => { const li = document.querySelector("#cardgrid li.cc").cloneNode(true);
              li.querySelector(".kebab").remove();
              li.querySelector(".pic").setAttribute("data-card", "Zed // Zed");
              document.querySelector("#cardgrid").append(li); }"""
        )
        expect(page.locator("#cardgrid li.cc").last.locator(".kebab")).to_have_attribute(
            "aria-label", "Menu for Zed"
        )
