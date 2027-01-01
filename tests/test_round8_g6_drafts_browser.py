from __future__ import annotations

import re

import pytest

from .test_row_menus_browser import box, browser, rows
from .test_viewer_menus_printings_browser import at
from .waits import expect, form_aged, open_page, poll, reload_page, settled

pytest.importorskip("playwright")

__all__ = ["browser", "rows"]

KEPT = """() => Object.keys(localStorage).filter((k) => k.startsWith('mtg_draft:'))
  .map((k) => JSON.parse(localStorage[k]).v)"""
OPEN = """() => document.querySelectorAll('details')
  .forEach((d) => { if (d.querySelector('form.rp-paste-f')) d.open = true; })"""
LIST = "form.rp-paste-f textarea"
HELD = "() => document.activeElement === document.body ? '' : document.activeElement.textContent.trim()"


def _said(number: int, text: str, root: int, who: str = "amy", uid: int = 78) -> dict:
    return {
        "id": number,
        "text": text,
        "owner": {"id": uid, "username": who, "avatar": None, "frame": None},
        "parent": root,
        "originalPost": root,
        "createdAt": "2026-10-01T10:00:00Z",
        "editedAt": None,
        "points": 0,
        "userInput": 0,
        "childrenCount": 0,
        "children": {"count": 0, "results": []},
        "archived": False,
        "locked": False,
        "type": 4,
    }


@pytest.fixture(autouse=True)
def talk(rows):
    ark = rows[0].ark
    rows[0].app.state.gateway.archidekt.pacer.max_per_minute = 0
    ark.comments[300042] = [_said(501, "First of amy", 300042), _said(502, "Second of amy", 300042)]
    ark.comments[700001] = [_said(601, "Forum words of amy", 700001)]
    yield ark


def _thread(page, number: int) -> None:
    page.evaluate("() => document.querySelector('#comments .thread').scrollIntoView({ block: 'center' })")
    page.locator(f"#c{number}").wait_for()


def _menu(page, number: int, words: str) -> None:
    page.locator(f"#c{number} .who .kebab").click()
    page.locator(".ctxmenu [role=menuitem]", has_text=words).first.click()


def _reports(page, base: str) -> None:
    open_page(page, base + "/reports")
    page.evaluate(OPEN)


@pytest.mark.parametrize(("path", "number"), [("/decks/42", 501), ("/forum/thread/700001", 601)])
def test_a_typed_report_is_back_when_its_box_opens_again(browser, rows, path: str, number: int) -> None:
    with at(browser, rows, path) as page:
        _thread(page, number)
        field = page.locator("#reportcomment textarea").first
        _menu(page, number, "Report")
        field.press_sequentially("My long report")
        box(page).locator(".bx").click()
        expect(box(page)).to_have_count(0)
        _menu(page, number, "Report")
        expect(field).to_have_value("My long report")
        expect(page.locator("#reportcomment .draft-note")).to_contain_text("Your unsent draft is back.")
        field.press_sequentially("!")
        assert page.evaluate(KEPT)[0]["message"] == "My long report!"


@pytest.mark.parametrize("how", ["lost", "502"])
def test_a_list_that_never_arrived_is_still_there(browser, rows, how: str) -> None:
    with at(browser, rows, "/reports") as page:
        page.evaluate(OPEN)
        page.locator(LIST).fill("1 Sol Ring\n30 Forest")
        page.route(
            "**/reports/test",
            lambda r: (
                r.abort("connectionreset")
                if how == "lost"
                else r.fulfill(status=502, content_type="text/html", body="Bad gateway")
            ),
        )
        with page.expect_event("requestfinished" if how == "502" else "requestfailed"):
            page.evaluate("() => document.querySelector('form.rp-paste-f').requestSubmit()")
        page.wait_for_url(lambda url: not url.endswith("/reports"))
        _reports(page, rows[0].base)
        expect(page.locator(LIST)).to_have_value("1 Sol Ring\n30 Forest")


def test_the_arrival_of_one_tab_leaves_the_newer_text_of_another(browser, rows) -> None:
    with at(browser, rows, "/reports") as first:
        other = first.context.new_page()
        _reports(other, rows[0].base)
        first.evaluate(OPEN)
        held: list = []
        first.locator(LIST).fill("1 Sol Ring")
        first.route("**/reports/test", lambda r: held.append(r))
        first.evaluate("() => { document.querySelector('form.rp-paste-f').requestSubmit(); }")
        poll(first, lambda: bool(held))
        other.locator(LIST).fill("40 Island")
        held[0].continue_()
        first.wait_for_url(re.compile(r"/reports/[^/]+$|/reports\?|/check"), timeout=15000)
        settled(first)
        reload_page(other)
        expect(other.locator(LIST)).to_have_value("40 Island")


def test_a_list_that_arrived_does_not_come_back(browser, rows) -> None:
    with at(browser, rows, "/reports") as page:
        page.evaluate(OPEN)
        page.locator(LIST).fill("1 Sol Ring")
        with page.expect_navigation():
            page.evaluate("() => { document.querySelector('form.rp-paste-f').requestSubmit(); }")
        settled(page)
        _reports(page, rows[0].base)
        expect(page.locator(LIST)).to_have_value("")


def test_a_reply_keeps_its_target_after_a_reload(browser, rows, talk) -> None:
    with at(browser, rows, "/decks/42") as page:
        _thread(page, 501)
        _menu(page, 501, "Reply")
        page.locator("#ctext").press_sequentially("I agree")
        reload_page(page)
        _thread(page, 501)
        expect(page.locator("#ctext")).to_have_value("I agree")
        expect(page.locator(".replyto")).to_contain_text("Replying to amy")
        page.locator("form.newcomment button[type=submit]").click()
        page.locator(".confirmbar button", has_text="Post").click()
        expect(page.locator("#ctext")).to_have_value("")
        made = [c for c in talk.comments[300042] if c["id"] not in (501, 502)]
        assert [c["parent"] for c in made] == [501]


def test_a_reply_whose_comment_is_gone_says_where_it_would_go(browser, rows, talk) -> None:
    with at(browser, rows, "/decks/42") as page:
        _thread(page, 501)
        _menu(page, 501, "Reply")
        page.locator("#ctext").press_sequentially("I agree")
        talk.comments[300042] = [c for c in talk.comments[300042] if c["id"] != 501]
        reload_page(page)
        _thread(page, 502)
        expect(page.locator(".replyto")).to_contain_text("is gone")
        expect(page.locator("#ctext")).to_have_value("I agree")


def test_a_comment_whose_answer_was_lost_is_posted_once(browser, rows, talk) -> None:
    with at(browser, rows, "/decks/42") as page:
        _thread(page, 501)
        seen: list[int] = []

        def lose(route) -> None:
            seen.append(1)
            if len(seen) == 1:
                route.fetch()
                route.abort("connectionreset")
            else:
                route.continue_()

        page.route(
            "**/social/api/decks/42/comments",
            lambda r: lose(r) if r.request.method == "POST" else r.continue_(),
        )
        page.locator("#ctext").fill("Only once")
        for n in (1, 2):
            page.locator("form.newcomment button[type=submit]").click()
            page.locator(".confirmbar button", has_text="Post").click()
            poll(page, lambda n=n: len(seen) >= n)
            if n == 1:
                expect(page.locator("form.newcomment .notice.error")).to_be_visible()
        expect(page.locator("#ctext")).to_have_value("")
        made = [c for c in talk.comments[300042] if c["id"] not in (501, 502)]
        assert len(seen) == 2 and len(made) == 1


def test_text_typed_while_a_comment_is_sent_stays_a_draft(browser, rows) -> None:
    with at(browser, rows, "/decks/42") as page:
        _thread(page, 501)
        other = page.context.new_page()
        open_page(other, rows[0].base + "/decks/42")
        _thread(other, 501)
        held: list = []
        page.route(
            "**/social/api/decks/42/comments",
            lambda r: held.append(r) if r.request.method == "POST" else r.continue_(),
        )
        page.locator("#ctext").fill("From the first")
        page.locator("form.newcomment button[type=submit]").click()
        page.locator(".confirmbar button", has_text="Post").click()
        poll(page, lambda: bool(held))
        other.locator("#ctext").fill("From the second")
        held[0].continue_()
        expect(page.locator("#ctext")).to_have_value("")
        assert [v["text"] for v in other.evaluate(KEPT) if "text" in v] == ["From the second"]


def test_a_draft_opens_the_fold_it_came_back_in(browser, rows) -> None:
    with at(browser, rows, "/decks/42/compare") as page:
        fold = page.locator("details.fold", has=page.locator("textarea")).first
        fold.locator("summary").click()
        fold.locator("textarea").fill("1 Sol Ring")
        reload_page(page)
        expect(page.locator(".draft-note").first).to_be_visible()
        expect(fold.locator("textarea")).to_be_visible()
        expect(fold.locator("textarea")).to_have_value("1 Sol Ring")


def test_the_focus_stays_on_the_button_that_was_pressed(browser, rows) -> None:
    with at(browser, rows, "/decks/42") as page:
        like = page.locator("[data-social=vote]").first
        was = like.get_attribute("data-state")
        like.click()
        page.locator(".banner .confirm .btn-primary").first.click()
        expect(like).not_to_have_attribute("data-state", was or "")
        assert like.evaluate("(e) => e === document.activeElement")


def test_a_late_first_read_leaves_the_pressed_follow_alone(browser, rows) -> None:
    with at(browser, rows, "/healthz") as page:
        reads: list = []
        page.route(
            re.compile(r".*/social/api/.*follow.*"),
            lambda r: reads.append(r) if r.request.method == "GET" else r.continue_(),
        )
        open_page(page, rows[0].base + "/users/amy", idle=False)
        poll(page, lambda: bool(reads))
        btn = page.locator("[data-social=follow]").first
        btn.click()
        if page.locator(".confirm .btn-primary").count():
            page.locator(".confirm .btn-primary").first.click()
        expect(btn).to_have_attribute("aria-pressed", "true")
        reads[0].fulfill(json={"ok": True, "following": False})
        page.wait_for_timeout(300)
        assert btn.get_attribute("aria-pressed") == "true"


def test_each_failed_try_for_more_comments_leaves_one_message(browser, rows, talk) -> None:
    talk.comments[300042] = [_said(1000 + n, f"Number {n}", 300042) for n in range(12)]
    talk.comment_page_size = 5
    with at(browser, rows, "/decks/42") as page:
        page.evaluate("() => document.querySelector('#comments .thread').scrollIntoView({ block: 'center' })")
        more = page.locator("#comments .thread button", has_text="Show more comments").first
        more.wait_for()
        page.route(re.compile(r".*/comments\?.*page=2.*"), lambda r: r.abort("connectionreset"))
        wrap = more.locator("xpath=..")
        for _ in range(3):
            with page.expect_event("requestfailed"):
                more.click()
            expect(more).to_be_enabled()
            expect(wrap.locator("span").first).to_be_visible()
        assert wrap.locator("span").count() <= 1, wrap.inner_text()


SWITCH = "form[data-saves] input[type=checkbox]"


def test_a_switch_pressed_during_the_read_back_never_shows_what_was_not_sent(browser, rows) -> None:
    with at(browser, rows, "/account/details/email") as page:
        switch = page.locator(SWITCH).first
        before = switch.is_checked()
        sent: list = []
        reads: list = []

        def post(route) -> None:
            sent.append(1)
            if len(sent) == 1:
                route.fetch()
                route.abort("connectionreset")
            else:
                route.continue_()

        page.route("**/account/profile", post)
        page.route(
            "**/account/details/email",
            lambda r: reads.append(r) if r.request.resource_type == "fetch" else r.continue_(),
        )
        form_aged(page)
        switch.evaluate("(e) => e.click()")
        poll(page, lambda: bool(reads))
        switch.evaluate("(e) => e.click()")
        reads[0].continue_()
        expect(page.locator(".toast")).to_contain_text("Saved on Archidekt.")
        shown = switch.is_checked()
        page.unroute_all()
        open_page(page, rows[0].base + "/account/details/email")
        assert page.locator(SWITCH).first.is_checked() == shown == (not before)
