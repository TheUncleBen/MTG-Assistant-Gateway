from __future__ import annotations

import re

import pytest

from .test_deck_categories import _give_categories
from .test_round8_g6_boxes_browser import LATER, PHONE, SECOND_BOX, SETTINGS, TWICE
from .test_round8_g6_drafts_browser import _menu, _said, _thread
from .test_row_menus_browser import BREWS, DECK, FOLDER, box, browser, pick, rows
from .test_viewer_menus_printings_browser import at, grow
from .waits import expect, open_page, poll, quiet, redrawn, reload_page, resize, settled, sized, still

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
        still(page)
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
        settled(page)
        page.keyboard.press("Escape")
        opener.evaluate("(e) => e.click()")
        quiet(page)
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


@pytest.mark.parametrize("width", [360, 412])
def test_the_tabs_of_the_export_box_keep_their_height_on_a_phone(browser, rows, width: int) -> None:
    with at(browser, rows, "/decks/42/export", width, 780, **PHONE) as page:
        tabs = page.locator("#export .xtabs")
        tabs.wait_for()
        redrawn(page)
        assert tabs.bounding_box()["height"] >= 44
        for tab in tabs.locator("button, a, label").all():
            assert tab.evaluate("(e) => e.getBoundingClientRect().height") >= 44


@pytest.mark.parametrize("width", [390, 600, 720])
def test_a_forum_number_keeps_a_gap_to_its_label(browser, rows, width: int) -> None:
    with at(browser, rows, "/forum", width, 780, **PHONE) as page:
        gaps = page.evaluate(
            """() => [...document.querySelectorAll('.fm .fm-n')].map((n) => {
              const c = n.querySelector('.cl'), v = n.querySelector('.cv');
              if (!c || !v || getComputedStyle(c).display === 'none' || c.offsetWidth < 2) return null;
              const a = document.createRange(), b = document.createRange();
              a.selectNodeContents(c); b.selectNodeContents(v);
              return b.getBoundingClientRect().left - a.getBoundingClientRect().right; })
              .filter((x) => x !== null)"""
        )
        assert all(gap >= 3 for gap in gaps), gaps
        if width == 390:
            assert gaps


@pytest.mark.parametrize("height", [640, 660])
def test_a_box_that_scrolls_whole_keeps_its_buttons_in_view(browser, rows, height: int) -> None:
    with at(browser, rows, "/decks", 360, height, **PHONE) as page:
        page.evaluate(sized("() => { document.documentElement.style.fontSize = '28px'; }"))
        pick(page, FOLDER, "New folder")
        box(page).locator(".acts button").first.wait_for()
        redrawn(page)
        still(page)
        ends = (
            box(page)
            .locator(".acts button")
            .evaluate_all("(all) => all.map((e) => e.getBoundingClientRect().bottom)")
        )
        assert ends and max(ends) <= height, ends


def test_a_short_menu_ends_over_the_bottom_menu(browser, rows) -> None:
    with at(browser, rows, "/decks/42", 412, 915, **PHONE) as page:
        button = page.locator(".decktestbtn").first
        page.evaluate(
            """() => { const e = document.querySelector('.decktestbtn'), d = document.createElement('div');
              d.style.height = (560 - e.getBoundingClientRect().top) + 'px';
              document.querySelector('main').prepend(d); }"""
        )
        button.click()
        redrawn(page)
        menu, tabs = (page.locator(x).first.bounding_box() for x in (".cs-menu", ".tabbar"))
        assert menu["width"] < 412 and menu["y"] + menu["height"] <= tabs["y"] + 1, (menu, tabs)


def test_an_edit_that_is_given_up_leaves_the_focus_on_the_comments_menu(browser, rows, talk) -> None:
    mine = talk._user_id("alice")
    talk.comments[300042] = [_said(503, "Mine", 300042, "alice", mine)]
    with at(browser, rows, "/decks/42") as page:
        _thread(page, 503)
        held = "() => document.activeElement.className"
        _menu(page, 503, "Edit")
        page.locator("form.editcomment button", has_text="Cancel").click()
        assert "kebab" in page.evaluate(held)
        _menu(page, 503, "Delete")
        page.locator("#c503 .confirmbar button", has_text="Keep").click()
        assert "kebab" in page.evaluate(held)


def test_select_stands_beside_the_count_of_the_binder_where_both_fit(browser, rows) -> None:
    with at(browser, rows, "/collection", 600, 900) as page:
        page.evaluate(TWICE)
        redrawn(page)
        count, button = (
            page.locator(f".spanel .rbar > {s}").first.bounding_box() for s in (".cnt", ".col-select")
        )
        assert button["y"] < count["y"] + count["height"] and button["x"] > count["x"]


def test_the_sort_words_of_a_member_page_stay_on_one_line(browser, rows) -> None:
    with at(browser, rows, "/users/alice", 360, 780, **PHONE) as page:
        words = page.locator(".spanel .rbar .sortcw .msel-txt:visible").first
        words.wait_for()
        assert words.evaluate("(e) => e.offsetHeight") <= 24


def test_the_line_about_currency_stands_clear_of_the_last_field(browser, rows) -> None:
    with at(browser, rows, "/watchlist", 390, 780, **PHONE) as page:
        gap = page.evaluate(
            """() => { window.MtgBox.openElement(document.getElementById('w-alerts'));
              const a = document.querySelector('#w-alerts .af'), p = a.nextElementSibling;
              return p.getBoundingClientRect().top - a.getBoundingClientRect().bottom; }"""
        )
        assert gap >= 8
