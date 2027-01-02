from __future__ import annotations

import json
import re

import pytest

from .test_alerts_center_browser import _alerts
from .test_deck_categories import _give_categories
from .test_row_menus_browser import BREWS, CONTENTS, DECK, FOLDER, JOB, box, browser, holds, pick, rows
from .test_viewer_menus_printings_browser import answers, at, grow
from .waits import expect, poll, redrawn, settled, sized

pytest.importorskip("playwright")

__all__ = ["browser", "rows"]

SETTINGS = "/decks/42/settings#categories"
PHONE = {"has_touch": True, "is_mobile": True}
OTHER = "li.deck[data-deck-id='202']"
RENAME = re.compile(r".*/decks/api/decks/42/rename$")
SECOND_BOX = """() => { const i = document.createElement('input'); i.id = 'second';
  window.MtgBox.open({ title: 'Second', body: i, actions: [] }); }"""
LATER = "(e) => { setTimeout(() => e.click(), 0); }"
TWICE = sized("() => { document.documentElement.style.fontSize = '200%'; }")
INSIDE = """(sel) => { const e = document.querySelector(sel), b = e.closest('.body');
  const r = e.getBoundingClientRect(), p = b.getBoundingClientRect();
  return r.top >= p.top - 1 && r.bottom <= p.bottom + 1 && r.bottom <= innerHeight; }"""


@pytest.fixture(scope="module", autouse=True)
def categories(rows) -> None:
    _give_categories(rows[0].ark)


@pytest.fixture(autouse=True)
def without_waiting(rows) -> None:
    rows[0].app.state.gateway.archidekt.pacer.max_per_minute = 0


def _rename_then_second_box(page, said: dict):
    held: list = []
    page.route(RENAME, lambda r: held.append(r))
    pick(page, DECK, "Rename")
    page.locator("#mb-name").fill("Another name")
    box(page).locator(".acts button", has_text="Rename").click()
    poll(page, lambda: bool(held))
    page.keyboard.press("Escape")
    expect(box(page)).to_have_count(0)
    page.evaluate(SECOND_BOX)
    page.locator("#second").fill("typed here")
    held[0].fulfill(**said)
    return page.locator("#second")


@pytest.mark.parametrize("good", [True, False])
def test_a_late_answer_leaves_the_box_that_is_open_now(browser, rows, good: bool) -> None:
    said = (
        {"json": {"ok": True, "name": "Another name"}}
        if good
        else {
            "status": 502,
            "headers": {"X-MTG-Answered": "1", "Content-Type": "application/json"},
            "body": json.dumps({"ok": False, "message": "Archidekt refused the change."}),
        }
    )
    with at(browser, rows, BREWS) as page:
        second = _rename_then_second_box(page, said)
        toast = page.locator(".toast")
        if good:
            expect(toast).to_contain_text("is now “Another name” on Archidekt.")
        else:
            expect(toast).to_contain_text("was not renamed: Archidekt refused the change.")
        expect(second).to_have_value("typed here")
        expect(box(page)).to_have_count(1)
        if good:
            expect(toast.locator("button", has_text="Reload")).to_be_visible()


def test_the_home_tile_takes_the_new_name_at_once(browser, rows) -> None:
    with at(browser, rows, "/") as page:
        page.route(RENAME, lambda r: r.fulfill(json={"ok": True, "name": "Another name"}))
        tile = page.locator("[data-deck-id='42']").first
        tile.locator(".kebab").first.click()
        page.locator(".ctxmenu [role=menuitem]", has_text="Rename").first.click()
        page.locator("#mb-name").fill("Another name")
        box(page).locator(".acts button", has_text="Rename").click()
        expect(page.locator(".toast")).to_contain_text("Another name")
        expect(tile).to_contain_text("Another name")


def test_a_second_press_on_clone_makes_no_second_copy(browser, rows) -> None:
    with at(browser, rows, BREWS) as page:
        asked: list = []
        page.route(re.compile(r".*/decks/42/clone$"), lambda r: (asked.append(r), r.fulfill(status=204)))
        page.locator(f"{DECK} .kebab").first.click()
        page.locator(".ctxmenu [role=menuitem]", has_text="Clone deck").evaluate(LATER)
        expect(page.locator(".toast")).to_contain_text("…")
        poll(page, lambda: len(asked) == 1)
        page.locator(f"{DECK} .kebab").first.evaluate("(e) => e.click()")
        page.locator(".ctxmenu [role=menuitem]", has_text="Clone deck").evaluate("(e) => e.click()")
        expect(page.locator(".toast")).to_contain_text("still working")
        page.wait_for_timeout(400)
        assert len(asked) == 1


def test_the_price_alert_box_sends_what_the_page_showed(browser, rows) -> None:
    with at(browser, rows, "/watchlist") as page:
        page.locator(".tr[id^='wr-'] .wcard").first.click(button="right")
        page.get_by_role("menuitem", name="Price alert…").click()
        form = page.locator("#wx-alert-box-f")
        names = (
            "(f) => [...f.querySelectorAll('input[type=hidden]')].map((e) => e.name + '=' + e.value).sort()"
        )
        row = page.evaluate(
            """() => [...document.querySelectorAll('form:not(#wx-alert-box-f)')]
              .filter((f) => f.querySelector('[name=alert_drop],[name=alert_below]'))
              .filter((f) => f.querySelector('[name=watch_id]'))
              .map((f) => [...f.querySelectorAll('input[type=hidden]')]
                .map((e) => e.name + '=' + e.value).sort())[0]"""
        )
        assert row and form.evaluate(names) == row
        assert any(n.startswith("seen=") for n in row)
        expect(box(page).locator("h2")).to_have_text("Price alert: “Sol Ring”")


def _cats(page, name: str = "Ramp") -> None:
    page.locator(f"button[name=delete][data-name='{name}']").first.click()
    expect(box(page).locator("h2")).to_have_text(f"Delete “{name}”?")


def test_deleting_a_category_says_and_offers_the_same_as_on_the_deck_page(browser, rows) -> None:
    with at(browser, rows, SETTINGS) as page:
        _cats(page)
        ask = box(page)
        assert ask.locator(".acts button").all_inner_texts() == ["Keep it", "Delete category"]
        button = ask.locator(".acts button", has_text="Delete category")
        expect(button).to_be_disabled()
        why = button.get_attribute("aria-describedby")
        expect(page.locator(f"#{why}")).to_contain_text("Pick where")
        pickers = ask.locator("select")
        assert "Stay, without a category" in pickers.locator("option").all_inner_texts()
        sent: list[str] = []
        page.route(
            re.compile(r".*/decks/42/.*"),
            lambda r: (
                (sent.append(r.request.post_data or ""), r.fulfill(body="ok"))
                if r.request.method == "POST"
                else r.continue_()
            ),
        )
        pickers.select_option(label="Stay, without a category")
        expect(button).to_be_enabled()
        expect(ask.locator("[data-move-warn]")).to_contain_text(
            "listed by their type or their other category"
        )
        button.click()
        poll(page, lambda: bool(sent))
        assert "no_category=1" in sent[0] and "move_cards_to" not in sent[0]


@pytest.mark.parametrize("width", [360, 673])
def test_the_field_a_grey_button_waits_for_is_in_view(browser, rows, width: int) -> None:
    with at(browser, rows, SETTINGS, width, 780, **PHONE) as page:
        page.evaluate(TWICE)
        _cats(page)
        redrawn(page)
        assert page.evaluate(INSIDE, ".mtgbox[role=dialog]:not([hidden]) select")


def test_a_folder_job_without_connection_can_be_closed_and_is_told_later(browser, rows) -> None:
    with at(browser, rows, "/decks") as page:
        page.clock.install()
        answers(page, CONTENTS, holds({"decks": 1, "packages": 0, "folders": 0}))
        page.route(
            re.compile(r".*/decks/api/folders/504/delete$"),
            lambda r: r.fulfill(json={"ok": True, "job": {"id": "j1"}}),
        )
        away = [True]
        page.route(
            JOB,
            lambda r: (
                r.abort() if away[0] else r.fulfill(json={"ok": True, "job": {"id": "j1", "state": "done"}})
            ),
        )
        pick(page, FOLDER, "Delete folder…")
        page.locator("#mb-typed").fill("Archive")
        box(page).locator(".acts button", has_text="Delete folder").click()

        def told() -> bool:
            page.clock.run_for(3000)
            return box(page).locator(".progress", has_text="No connection.").count() > 0

        poll(page, told)
        expect(box(page).locator(".progress")).to_contain_text("No connection.")
        box(page).locator(".acts button", has_text="Close").click()
        expect(box(page)).to_have_count(0)
        page.evaluate(SECOND_BOX)
        away[0] = False
        page.clock.run_for(3100)
        expect(page.locator(".toast")).to_contain_text("The folder “Archive” is deleted from Archidekt.")
        expect(box(page)).to_have_count(1)


def test_a_box_from_the_page_listens_once_however_often_it_opens(browser, rows) -> None:
    with at(browser, rows, "/decks/42") as page:
        page.evaluate(
            """() => { window.__ears = 0; const was = EventTarget.prototype.addEventListener;
              EventTarget.prototype.addEventListener = function (t, f, o) {
                if (this.nodeType === 1 && this.matches('#r8box, #r8box *')) {
                  window.__ears += 1;
                  if (o && o.signal) o.signal.addEventListener('abort', () => { window.__ears -= 1; });
                }
                return was.call(this, t, f, o); };
              const d = document.createElement('div'); d.id = 'r8box'; d.hidden = true;
              d.innerHTML = '<h2>Title</h2><div class="body"><input></div>' +
                '<div class="acts"><button type="button">Save</button></div>';
              document.body.append(d); }"""
        )
        counts = []
        for _ in range(4):
            page.evaluate("() => window.MtgBox.openElement(document.getElementById('r8box'))")
            redrawn(page)
            counts.append(page.evaluate("() => window.__ears"))
            page.keyboard.press("Escape")
            expect(box(page)).to_have_count(0)
        assert counts[0] > 0 and counts[-1] == counts[1], counts


def test_open_all_alerts_carries_an_arrow_and_no_tick(browser, rows) -> None:
    with at(browser, rows, "/decks") as page:
        got = page.evaluate(
            """() => { const draw = (n) => { const d = document.createElement('i');
                d.append(window.MtgMenu.icon(n)); return d.querySelector('svg').innerHTML; };
              const b = window.MtgBox.button('Open all alerts', 'primary', null);
              window.MtgBox.dress(b);
              const s = b.querySelector('svg');
              return [s && s.innerHTML, draw('next'), draw('check')]; }"""
        )
        assert got[0] == got[1] != got[2]


def _sample(page, body: str, acts: str = "") -> None:
    page.evaluate(
        """([body, acts]) => { const b = window.MtgBox;
          const d = document.createElement('div'); d.innerHTML = body;
          b.open({ title: 'Sample', body: d, actions: acts.split('|').filter(Boolean)
            .map((w, i) => b.button(w, i ? 'primary' : 'btn', null)) }); }""",
        [body, acts],
    )
    redrawn(page)


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_nothing_is_drawn_between_the_last_line_and_the_buttons(browser, rows, theme: str) -> None:
    with at(browser, rows, "/decks", 360, 780, color_scheme=theme, **PHONE) as page:
        _sample(page, "<p>" + "Words of a long box. " * 120 + "</p>", "Cancel|Save")
        body = box(page).locator(".body")
        for at_end in (False, True):
            body.evaluate("(e, end) => { e.scrollTop = end ? e.scrollHeight : 0; }", at_end)
            redrawn(page)
            assert body.evaluate("(e) => getComputedStyle(e).backgroundImage") == "none"


@pytest.mark.parametrize("width", [360, 720, 1280])
def test_buttons_that_share_a_row_are_equally_wide(browser, rows, width: int) -> None:
    with at(browser, rows, "/decks", width, 800) as page:
        _sample(page, "<p>Words.</p>", "No|Save every change")
        tops = page.evaluate(
            """() => [...document.querySelectorAll('.mtgbox .acts button')]
              .map((b) => b.getBoundingClientRect()).map((r) => [Math.round(r.top), r.width])"""
        )
        if tops[0][0] == tops[1][0]:
            assert abs(tops[0][1] - tops[1][1]) <= 1, tops


def test_the_field_of_a_folder_box_keeps_one_gap_to_the_next(browser, rows) -> None:
    with at(browser, rows, "/decks", 360, 780, **PHONE) as page:
        pick(page, FOLDER, "New folder inside")
        page.locator("#mb-finside").wait_for()
        gap = page.evaluate(
            """() => { const f = [...document.querySelectorAll('.mtgbox[role=dialog]:not([hidden]) .field')]
                .map((e) => e.getBoundingClientRect());
              return f[1].top - f[0].bottom; }"""
        )
        assert 8 <= gap <= 13, gap


MOVE = """() => { const l = [...document.querySelectorAll('.mtgbox[role=dialog]:not([hidden]) .tree label')].find(
  (e) => e.getClientRects().length);
  const i = l.querySelector('input').getBoundingClientRect(), s = l.querySelector('svg');
  return [i.width, s ? s.getBoundingClientRect().width : 0]; }"""


def test_the_round_choice_of_move_the_folder_grows_with_the_text(browser, rows) -> None:
    with at(browser, rows, "/decks", 360, 780, **PHONE) as page:
        pick(page, FOLDER, "Move")
        page.locator(".mtgbox .tree label:visible").first.wait_for()
        small = page.evaluate(MOVE)
        page.evaluate(TWICE)
        redrawn(page)
        big = page.evaluate(MOVE)
        assert big[0] >= 1.6 * small[0], (small, big)
        assert not small[1] or big[1] >= 1.6 * small[1], (small, big)


def test_a_form_in_a_box_stays_busy_until_its_answer(browser, rows) -> None:
    with at(browser, rows, "/decks/42") as page:
        page.clock.install()
        _sample(page, "<form method='post' action='/decks/42/slow'><button id='go'>Clone</button></form>")
        page.route("**/decks/42/slow", lambda r: r.fulfill(status=204))
        page.locator("#go").evaluate(LATER)
        page.clock.run_for(100)
        assert page.evaluate("() => document.querySelector('#go').getAttribute('aria-busy') === 'true'")
        page.clock.run_for(15000)
        assert page.evaluate("() => document.querySelector('#go').getAttribute('aria-busy') === 'true'")


def test_a_short_menu_of_a_button_with_words_opens_under_it_on_a_phone(browser, rows) -> None:
    with at(browser, rows, "/decks/42", 360, 780, **PHONE) as page:
        button = page.locator(".decktestbtn").first
        button.click()
        menu = page.locator(".cs-menu")
        redrawn(page)
        edge, under = menu.bounding_box(), button.bounding_box()
        assert abs(edge["y"] - under["y"] - under["height"]) <= 8 and edge["width"] < 340, (edge, under)
        page.keyboard.press("Escape")
        page.locator("li.deck .kebab, .banner .deckmorebtn, .banner button", has_text="More").first.click()
        redrawn(page)
        edge = menu.bounding_box()
        assert edge["width"] == 360 and abs(edge["y"] + edge["height"] - 780) <= 1, edge


def test_a_short_menu_without_room_under_its_button_is_a_sheet(browser, rows) -> None:
    with at(browser, rows, "/decks/42", 360, 780, **PHONE) as page:
        grow(page)
        page.locator(".decktestbtn").first.click()
        redrawn(page)
        edge = page.locator(".cs-menu").bounding_box()
        assert edge["width"] == 360, edge


def test_the_export_box_has_one_scroller_on_a_phone(browser, rows) -> None:
    with at(browser, rows, "/decks/42/export", 360, 780, **PHONE) as page:
        grow(page)
        settled(page)
        inner = page.evaluate(
            """() => [...document.querySelectorAll('.mtgbox .xpane textarea')].filter((e) => e.offsetWidth)
              .map((e) => e.scrollHeight - e.clientHeight)"""
        )
        assert inner and max(inner) <= 1, inner


def test_the_export_box_passes_on_the_sentence_about_custom_cards(browser, rows) -> None:
    words = "2 custom cards are only in the .json file"
    said = {"ok": True, "name": "X", "archidekt": "1 Sol Ring", "custom_note": words}
    with at(browser, rows, BREWS) as page:
        page.route(
            re.compile(r".*/decks/api/decks/42/export$"),
            lambda r: r.fulfill(json=said),
        )
        pick(page, DECK, "Export…")
        expect(box(page)).to_contain_text(words)


@pytest.mark.parametrize("width", [360, 1280])
def test_the_alerts_box_shows_alerts_before_its_tools_when_little_fits(browser, rows, width: int) -> None:
    _alerts(rows[0])
    with at(browser, rows, "/decks", width, 780) as page:
        page.evaluate(TWICE)
        page.locator("[data-bell]:visible").first.click()
        page.locator(".mtgbox.al-box .al-row").first.wait_for()
        redrawn(page)
        first, tools = page.evaluate(
            """() => ['.al-row', '.al-boxacts'].map((s) => document.querySelector('.mtgbox ' + s))
              .map((e) => e.getBoundingClientRect().top)"""
        )
        assert (first < tools) == (width == 360), (first, tools)


def test_the_bells_number_is_kept_for_each_member(browser, rows) -> None:
    with at(browser, rows, "/decks") as page:
        keys = page.evaluate("() => Object.keys(sessionStorage).concat(Object.keys(localStorage))")
        bells = [k for k in keys if k.startswith("mtg-bell")]
        assert bells and "mtg-bell" not in bells, keys
