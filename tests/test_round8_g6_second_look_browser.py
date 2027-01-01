from __future__ import annotations

import re

import pytest

from .test_round8_g6_boxes_browser import PHONE, TWICE
from .test_round8_g6_checked_browser import _late_delete, talk
from .test_round8_g6_drafts_browser import _menu, _said, _thread
from .test_row_menus_browser import BREWS, DECK, browser, rows
from .test_viewer_menus_printings_browser import at
from .waits import expect, open_page, poll, redrawn, reload_page

pytest.importorskip("playwright")

__all__ = ["browser", "rows", "talk"]

THREE_TIMES = """() => { setTimeout(async () => {
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  for (let n = 0; n < 3; n++) {
    document.querySelector("li.deck[data-deck-id='42'] .kebab").click();
    await wait(300);
    [...document.querySelectorAll('.ctxmenu [role=menuitem]')]
      .find((e) => e.textContent.includes('WORDS')).click();
    await wait(700);
  }
  window.allPressed = true;
  window.stop();
}, 50); }"""
LINK_WHILE_SENT = """() => { const d = document.createElement('div'); d.className = 'mtgbox';
  d.innerHTML = "<form method='post' action='/decks/42/slow'><input type='hidden' name='NAME' value='n1'>" +
    "<button id='go'>Save</button></form>";
  document.body.append(d);
  const go = d.querySelector('#go');
  setTimeout(async () => {
    const wait = (ms) => new Promise((r) => setTimeout(r, ms));
    go.click();
    await wait(300);
    location.hash = 'further';
    await wait(300);
    window.sentAfterTheLink = go.form.dataset.sending || '';
    window.stop();
  }, 50); }"""
CLONE_THEN_TEST = """() => { setTimeout(async () => {
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  for (const words of ['Clone deck', 'Run test']) {
    document.querySelector("li.deck[data-deck-id='42'] .kebab").click();
    await wait(300);
    [...document.querySelectorAll('.ctxmenu [role=menuitem]')]
      .find((e) => e.textContent.includes(words)).click();
    await wait(700);
  }
  window.saidAfterTheSecond = [...document.querySelectorAll('.toast')].map((e) => e.textContent).join(' ');
  window.stop();
}, 50); }"""
IPHONE = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1"
)


def _post(page) -> None:
    page.locator("form.newcomment button[type=submit]").click()
    page.locator(".confirmbar button", has_text="Post").click()


def test_clone_pressed_again_on_a_phone_is_the_same_request(browser, rows) -> None:
    with at(browser, rows, BREWS, 390, 844, user_agent=IPHONE, **PHONE) as page:
        asked: list = []
        page.route(re.compile(r".*/decks/42/clone$"), lambda r: asked.append(r.request.post_data))
        page.evaluate(THREE_TIMES.replace("WORDS", "Clone deck"))
        page.wait_for_function("() => window.allPressed")
        assert asked and len({re.search(r"menu_id=(\w+)", a)[1] for a in asked}) == 1


def test_run_test_pressed_again_on_a_phone_opens_its_page(browser, rows) -> None:
    with at(browser, rows, BREWS, 390, 844, user_agent=IPHONE, **PHONE) as page:
        asked: list = []
        page.route(re.compile(r".*/decks/42/report$"), lambda r: asked.append(r.request.url))
        page.evaluate(THREE_TIMES.replace("WORDS", "Run test"))
        page.wait_for_function("() => window.allPressed")
        assert len(asked) == 3


@pytest.mark.parametrize(("name", "kept"), [("other", "1"), ("save_id", "")])
def test_a_link_inside_the_page_frees_only_a_form_with_a_number(browser, rows, name: str, kept: str) -> None:
    with at(browser, rows, "/decks/42") as page:
        held: list = []
        page.route("**/decks/42/slow", lambda r: held.append(r))
        page.evaluate(LINK_WHILE_SENT.replace("NAME", name))
        page.wait_for_function("() => 'sentAfterTheLink' in window")
        assert len(held) == 1
        assert page.evaluate("() => window.sentAfterTheLink") == kept


@pytest.mark.parametrize(("path", "field"), [("/", "header input[data-suggest]"), ("/decks/42", "#quick")])
def test_enter_looks_the_words_up_after_a_broken_lookup(browser, rows, path: str, field: str) -> None:
    with at(browser, rows, path) as page:
        q = page.locator(f"{field}:visible").first
        q.click()
        q.press_sequentially("sol")
        page.locator(".suggest-list:not([hidden]) li").first.wait_for()
        asked: list = []

        def cut(route) -> None:
            if route.request.resource_type in ("fetch", "xhr"):
                asked.append(route.request.url)
                route.abort("connectionreset")
            else:
                route.continue_()

        page.route(re.compile(r".*q=arcan.*"), cut)
        with page.expect_event("requestfailed"):
            q.fill("arcan")
        redrawn(page)
        assert len(asked) == 1
        q.press("Enter")
        poll(page, lambda: len(asked) == 2)
        if path == "/":
            page.wait_for_url(re.compile(r".*q=arcan.*"))
        else:
            expect(page.locator(".toast").first).to_contain_text("Press Enter to try again")


ENTER_BETWEEN = """async () => {
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const q = document.querySelector('#quick'), real = window.fetch;
  const held = [];
  window.asked = [];
  window.fetch = (url, o) => {
    if (!/q=(arca|arcan)$/.test(String(url))) return real(url, o);
    window.asked.push(String(url));
    return new Promise((done) => held.push(() =>
      done(new Response(JSON.stringify({ names: [], complete: false })))));
  };
  const type = (v) => { q.value = v; q.dispatchEvent(new Event('input', { bubbles: true })); };
  type('arca');
  while (!held.length) await wait(5);
  type('arcan');
  held[0]();
  await wait(10);
  q.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }));
  await wait(700);
  return window.asked.filter((u) => u.endsWith('arcan')).length; }"""


def test_enter_between_two_lookups_asks_once(browser, rows) -> None:
    with at(browser, rows, "/decks/42") as page:
        q = page.locator("#quick")
        q.click()
        q.press_sequentially("sol")
        page.locator(".suggest-list:not([hidden]) li").first.wait_for()
        assert page.evaluate(ENTER_BETWEEN) == 1


def _far(page, talk) -> None:
    _thread(page, 501)
    _menu(page, 501, "Reply")
    page.locator("#ctext").press_sequentially("I agree")
    talk.comments[300042] = [_said(600 + n, f"Newer {n}", 300042) for n in range(5)] + talk.comments[300042]
    talk.comment_page_size = 2
    reload_page(page)
    _thread(page, 600)


def test_a_reply_reaches_a_comment_that_moved_pages_further(browser, rows, talk) -> None:
    with at(browser, rows, "/decks/42") as page:
        _far(page, talk)
        for number in (602, 604, 501):
            if not page.locator("#c501").count():
                page.locator("#comments .thread button", has_text="Show more comments").click()
                page.locator(f"#c{number}").wait_for()
        _post(page)
        expect(page.locator("#ctext")).to_have_value("")
        assert [c["parent"] for c in talk.comments[300042] if c["id"] > 1000] == [501]


def test_a_deleted_comment_is_no_target_any_more(browser, rows, talk) -> None:
    mine = talk._user_id("alice")
    talk.comments[300042] = [_said(503, "Mine", 300042, "alice", mine), *talk.comments[300042]]
    talk.comment_page_size = 2
    with at(browser, rows, "/decks/42") as page:
        _thread(page, 503)
        _menu(page, 503, "Copy link")
        page.evaluate("() => window.MtgComments.replyTo(503, 'alice', 1)")
        page.locator("#ctext").press_sequentially("More")
        _menu(page, 503, "Delete")
        page.locator("#c503 .confirmbar button", has_text="Delete").click()
        expect(page.locator("#c503")).to_have_count(0)
        expect(page.locator(".replyto")).to_contain_text("is gone")


def test_a_reply_stands_once_when_its_comment_is_loaded_later(browser, rows, talk) -> None:
    with at(browser, rows, "/decks/42") as page:
        _thread(page, 501)
        _menu(page, 501, "Reply")
        page.locator("#ctext").press_sequentially("I agree")
        talk.comments[300042] = [_said(600 + n, f"Newer {n}", 300042) for n in range(2)] + talk.comments[
            300042
        ]
        talk.comment_page_size = 2
        reload_page(page)
        _thread(page, 600)
        _post(page)
        expect(page.locator("#ctext")).to_have_value("")
        reply = page.locator("#comments .cmt", has_text="I agree")
        expect(reply.first).to_be_visible()
        page.locator("#comments .thread button", has_text="Show more comments").click()
        page.locator("#c501").wait_for()
        expect(page.locator("#c501 .cmt", has_text="I agree")).to_have_count(1)
        number = page.locator("#c501 .cmt").first.get_attribute("data-id")
        expect(page.locator(f"#comments .cmt[data-id='{number}']")).to_have_count(1)


def test_a_deleted_deck_is_not_counted_by_select(browser, rows) -> None:
    with at(browser, rows, BREWS) as page:
        held = _late_delete(page)
        page.locator(".decks-select").first.click()
        before = page.locator("#decks-list li.deck").count()
        held[0].fulfill(json={"ok": True, "notice": "deleted"})
        expect(page.locator(".toast").first).to_contain_text("is deleted from Archidekt")
        expect(page.locator("#decks-list li.deck[data-deck-id='42']")).to_have_count(0)
        page.evaluate("() => document.querySelector('.decks-all').click()")
        ticked = page.locator("#decks-list input[name=deck_id]:checked").count()
        assert ticked == before - 1
        expect(page.locator(".ui-bar[aria-label='Selected decks'] .count")).to_contain_text(str(ticked))


def test_the_focus_stays_when_a_lost_unfollow_is_read_again(browser, rows) -> None:
    with at(browser, rows, "/healthz") as page:
        reads: list = []

        def answer(route) -> None:
            if route.request.method != "GET":
                route.abort("connectionreset")
                return
            reads.append(route)
            unknown = {"unknown": True} if len(reads) == 1 else {}
            route.fulfill(json={"ok": True, "following": False, **unknown})

        page.route(re.compile(r".*/social/api/.*follow.*"), answer)
        open_page(page, rows[0].base + "/users/amy", idle=False)
        page.locator("[data-social=unfollow]").first.click()
        page.locator(".confirm button", has_text="Unfollow").click()
        expect(page.locator("[data-social=unfollow]")).to_have_count(0)
        assert page.evaluate("() => document.activeElement.getAttribute('data-social')") == "follow"
        expect(page.locator("body")).not_to_contain_text("Reload the page to see")


def test_the_line_about_a_clone_goes_when_the_loading_is_stopped(browser, rows) -> None:
    with at(browser, rows, BREWS) as page:
        asked: list = []
        page.route(re.compile(r".*/decks/42/clone$"), lambda r: asked.append(r))
        page.locator(f"{DECK} .kebab").first.click()
        page.locator(".ctxmenu [role=menuitem]", has_text="Clone deck").evaluate(
            """(e) => { setTimeout(() => e.click(), 0); setTimeout(() => {
              const lines = [...document.querySelectorAll('.toast')];
              window.saidBeforeTheStop = lines.map((t) => t.textContent).join(' ');
              window.stop(); }, 1200); }"""
        )
        poll(page, lambda: bool(asked))
        page.wait_for_function("() => 'saidBeforeTheStop' in window")
        assert "Cloning" in page.evaluate("() => window.saidBeforeTheStop")
        expect(page.locator(".toast", has_text="Cloning")).to_have_count(0)


def test_a_second_action_keeps_its_line_when_it_takes_the_place_of_the_first(browser, rows) -> None:
    with at(browser, rows, BREWS) as page:
        asked: list = []
        page.route(re.compile(r".*/decks/42/(clone|report)$"), lambda r: asked.append(r.request.url))
        page.evaluate(CLONE_THEN_TEST)
        page.wait_for_function("() => 'saidAfterTheSecond' in window")
        assert len(asked) == 2
        assert "Testing" in page.evaluate("() => window.saidAfterTheSecond")


def test_a_lost_undo_names_the_card_in_quotes(browser, rows) -> None:
    with at(browser, rows, "/decks/42") as page:
        made = {"ok": True, "created": True, "watch": {"watch_id": 1, "name": "Sol Ring", "created": True}}
        page.route("**/watchlist/api/watch", lambda r: r.fulfill(json=made | {"watch_id": 1}))
        page.route("**/watchlist/api/unwatch", lambda r: r.fulfill(status=502, body="<p>no</p>"))
        page.evaluate("() => { MtgCardMenu.watch({ name: 'Sol Ring' }); }")
        page.locator(".toast button", has_text="Undo").click()
        expect(page.locator(".toast.error")).to_contain_text("“Sol Ring” off your watchlist")


@pytest.mark.parametrize(("path", "field"), [("/collection", ".col-select"), ("/decks", ".decks-select")])
def test_select_is_as_wide_on_a_tablet_as_on_a_desktop(browser, rows, path: str, field: str) -> None:
    wide = []
    for width in (600, 720, 834, 1000):
        with at(browser, rows, path, width, 900) as page:
            page.evaluate(TWICE)
            redrawn(page)
            wide.append(page.locator(field).first.bounding_box()["width"])
    assert max(wide) - min(wide) <= 2, wide


def test_the_buttons_of_a_box_are_measured_again_after_their_words_changed(browser, rows) -> None:
    with at(browser, rows, "/decks") as page:
        page.locator("[data-box-open=newdeck]:visible").first.click()
        expect(page.locator("#ndf")).to_be_visible()
        redrawn(page)
        even = page.evaluate(
            """async () => {
              const acts = document.querySelector('.mtgbox-scrim .acts');
              const read = () => acts.style.getPropertyValue('--even');
              const before = read();
              acts.style.removeProperty('--even');
              document.dispatchEvent(new CustomEvent('mtg:short-words', { detail: [] }));
              await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
              return [before, read()]; }"""
        )
        assert even[0] and even[0] == even[1]


def test_a_box_of_a_fixed_height_leaves_no_gap_under_its_buttons(browser, rows) -> None:
    with at(browser, rows, "/decks", 412, 800) as page:
        gaps = page.evaluate(
            """async () => { const body = document.createElement('div');
              for (let n = 0; n < 40; n++) {
                const p = document.createElement('p');
                p.textContent = 'Row ' + n; p.style.cssText = 'margin:0 0 6px;height:37px';
                body.append(p);
              }
              const b = MtgBox.open({ title: 'Rows', body, actions: [MtgBox.button('OK', 'primary')] });
              const out = [];
              for (let h = 560; h < 604; h += 4) {
                b.panel.style.height = h + 'px';
                dispatchEvent(new Event('resize'));
                await new Promise((r) => setTimeout(r, 120));
                out.push(Math.round(b.panel.getBoundingClientRect().bottom
                  - b.panel.querySelector('.acts').getBoundingClientRect().bottom));
              }
              return out; }"""
        )
        assert max(gaps) <= 20, gaps
