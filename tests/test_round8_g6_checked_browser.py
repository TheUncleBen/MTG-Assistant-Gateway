from __future__ import annotations

import re

import pytest

from .test_deck_categories import _give_categories
from .test_round8_g6_boxes_browser import LATER, PHONE, SECOND_BOX, SETTINGS
from .test_round8_g6_drafts_browser import _menu, _said, _thread
from .test_row_menus_browser import BREWS, DECK, box, browser, pick, rows
from .test_viewer_menus_printings_browser import at, grow
from .waits import expect, open_page, poll, redrawn, reload_page, resize

pytest.importorskip("playwright")

__all__ = ["browser", "rows"]

DELETE = re.compile(r".*/decks/api/decks/42/delete$")
TALK = "**/social/api/decks/42/comments"
LEAVING = """() => { const b = document.querySelector('.mtgbox[role=dialog]:not([hidden]) .body');
  if (b.closest('.flow') || b.scrollHeight <= b.clientHeight + 1) return true;
  const end = b.getBoundingClientRect().bottom;
  return [...b.querySelectorAll('label, input, .msel-btn, textarea, p, button')]
    .filter((e) => e.getClientRects().length).map((e) => e.getBoundingClientRect())
    .some((r) => r.height > 8 && r.top < end - 4 && r.bottom > end + 2); }"""


@pytest.fixture(autouse=True)
def talk(rows):
    ark = rows[0].ark
    rows[0].app.state.gateway.archidekt.pacer.max_per_minute = 0
    ark.comments[300042] = [_said(501, "First of amy", 300042), _said(502, "Second of amy", 300042)]
    yield ark
    ark.comment_page_size = 0


@pytest.mark.parametrize(("width", "height"), [(673, 900), (720, 900)])
def test_the_new_deck_box_ends_inside_a_row_over_a_pick_list_too(browser, rows, width, height) -> None:
    with at(browser, rows, "/decks", width, height, **PHONE) as page:
        grow(page)
        page.locator("a[href='/decks/new']").first.click()
        redrawn(page)
        page.wait_for_timeout(400)
        assert page.evaluate(LEAVING)


def test_deleting_a_category_names_the_other_categories_of_its_cards(browser, rows) -> None:
    _give_categories(rows[0].ark)
    with at(browser, rows, SETTINGS) as page:
        page.locator("button.del[data-cards]:not([data-cards='0'])").first.evaluate("(e) => e.click()")
        box(page).locator("select").select_option(label="Without this category")
        expect(box(page).locator("[data-move-warn]")).to_contain_text(
            re.compile(r"unless (another category of it says|their other categories say) otherwise\.$")
        )


def test_a_reply_to_a_comment_on_a_later_page_keeps_its_target(browser, rows, talk) -> None:
    with at(browser, rows, "/decks/42") as page:
        _thread(page, 501)
        _menu(page, 501, "Reply")
        page.locator("#ctext").press_sequentially("I agree")
        newer = [_said(600 + n, f"Newer {n}", 300042) for n in range(3)]
        talk.comments[300042] = newer + talk.comments[300042]
        talk.comment_page_size = 3
        reload_page(page)
        _thread(page, 600)
        expect(page.locator(".replyto")).to_contain_text("Replying to amy")
        page.locator("#comments .thread button", has_text="Show more comments").click()
        page.locator("#c501").wait_for()
        expect(page.locator(".replyto")).to_contain_text("Replying to amy")


@pytest.mark.parametrize("lost", [True, False])
def test_a_follow_that_failed_is_read_again(browser, rows, lost: bool) -> None:
    with at(browser, rows, "/healthz") as page:
        reads: list = []
        state = {"ok": True, "following": True}

        def answer(route) -> None:
            if route.request.method == "GET":
                reads.append(route)
                if len(reads) > 1:
                    route.fulfill(json=state)
            elif lost:
                route.abort("connectionreset")
            else:
                route.fulfill(status=502, json={"ok": False, "error": "unavailable", "message": "No answer."})

        page.route(re.compile(r".*/social/api/.*follow.*"), answer)
        open_page(page, rows[0].base + "/users/amy", idle=False)
        poll(page, lambda: bool(reads))
        btn = page.locator("[data-social=follow]").first
        btn.click()
        page.locator(".confirm .btn-primary").first.click()
        expect(btn).to_have_attribute("aria-pressed", "true")


def _late_delete(page) -> list:
    held: list = []
    page.route(DELETE, lambda r: held.append(r))
    pick(page, DECK, "Delete")
    name = box(page).locator("#mb-typed")
    name.fill(name.get_attribute("placeholder"))
    box(page).locator(".acts button", has_text="Delete this deck").click()
    poll(page, lambda: bool(held))
    page.keyboard.press("Escape")
    expect(box(page)).to_have_count(0)
    return held


def test_a_deck_deleted_after_its_box_was_closed_leaves_the_page_alone(browser, rows) -> None:
    with at(browser, rows, BREWS) as page:
        held = _late_delete(page)
        page.evaluate(SECOND_BOX)
        page.locator("#second").fill("typed here")
        held[0].fulfill(json={"ok": True, "notice": "deleted"})
        toast = page.locator(".cards-toast, .toast").first
        expect(toast).to_contain_text("is deleted from Archidekt")
        expect(toast.locator("button", has_text="Reload")).to_be_visible()
        expect(page.locator(DECK)).to_be_hidden()
        assert page.locator("#second").input_value() == "typed here"


def test_home_stays_when_a_deleted_decks_answer_is_late(browser, rows) -> None:
    with at(browser, rows, "/") as page:
        held: list = []
        page.route(DELETE, lambda r: held.append(r))
        page.locator(".rd[data-deck-id='42'] .kebab").first.click()
        page.locator(".ctxmenu [role=menuitem]", has_text="Delete").first.click()
        name = box(page).locator("#mb-typed")
        name.fill(name.get_attribute("placeholder"))
        box(page).locator(".acts button", has_text="Delete this deck").click()
        poll(page, lambda: bool(held))
        page.keyboard.press("Escape")
        expect(box(page)).to_have_count(0)
        held[0].fulfill(json={"ok": True, "notice": "deleted"})
        expect(page.locator(".toast").first).to_contain_text("is deleted from Archidekt")
        page.wait_for_timeout(300)
        assert page.evaluate("() => location.pathname") == "/"
        expect(page.locator(".rd[data-deck-id='42']")).to_be_hidden()


def test_ticks_stay_when_a_late_answer_comes(browser, rows) -> None:
    with at(browser, rows, BREWS) as page:
        held: list = []
        page.route(re.compile(r".*/decks/api/decks/42/rename$"), lambda r: held.append(r))
        pick(page, DECK, "Rename")
        page.locator("#mb-name").fill("Another name")
        box(page).locator(".acts button", has_text="Rename").click()
        poll(page, lambda: bool(held))
        page.keyboard.press("Escape")
        expect(box(page)).to_have_count(0)
        page.evaluate("() => { document.body.classList.add('decks-selecting'); window.still = 1; }")
        held[0].fulfill(json={"ok": True, "name": "Another name"})
        expect(page.locator(".toast").first).to_contain_text("Another name")
        expect(page.locator(".toast button", has_text="Reload")).to_be_visible()
        assert page.evaluate("() => window.still") == 1


def test_a_comment_without_an_answer_says_so_after_a_reload(browser, rows, talk) -> None:
    with at(browser, rows, "/decks/42") as page:
        _thread(page, 501)

        def lose(route) -> None:
            if route.request.method != "POST":
                route.continue_()
                return
            route.fetch()
            route.abort("connectionreset")

        page.route(TALK, lose)
        page.locator("#ctext").fill("Did it arrive")
        page.locator("form.newcomment button[type=submit]").click()
        page.locator(".confirmbar button", has_text="Post").click()
        expect(page.locator("form.newcomment .notice.error")).to_be_visible()
        page.unroute(TALK)
        reload_page(page)
        _thread(page, 501)
        expect(page.locator("form.newcomment .draft-note")).to_contain_text("no answer came")


def test_a_box_opened_again_while_it_closes_shows_its_form(browser, rows) -> None:
    with at(browser, rows, "/decks") as page:
        opener = page.locator("[data-box-open=newdeck]:visible").first
        opener.click()
        expect(page.locator("#ndf")).to_be_visible()
        page.wait_for_timeout(400)
        page.keyboard.press("Escape")
        opener.evaluate("(e) => e.click()")
        page.wait_for_timeout(600)
        expect(page.locator("#ndf")).to_be_visible()
        assert page.locator(".mtgbox-scrim").count() == 1


def test_a_form_can_be_sent_again_after_the_loading_was_stopped(browser, rows) -> None:
    with at(browser, rows, "/decks/42") as page:
        page.evaluate(
            """() => { const d = document.createElement('div'); d.className = 'mtgbox';
              d.innerHTML = "<form method='post' action='/decks/42/slow'><button id='go'>Save</button>" +
                '</form>';
              document.body.append(d); }"""
        )
        held: list = []
        page.route("**/decks/42/slow", lambda r: held.append(r))
        page.locator("#go").evaluate(LATER)
        poll(page, lambda: bool(held))
        page.context.new_cdp_session(page).send("Page.stopLoading")
        resize(page, {"width": 1200, "height": 800})
        expect(page.locator("#go")).not_to_have_attribute("aria-busy", "true")
        assert page.evaluate("() => !document.querySelector('#go').form.dataset.sending")
