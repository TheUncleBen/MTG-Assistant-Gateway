from __future__ import annotations

import pytest

from .test_round8_g6_boxes_browser import BREWS, DECK, FOLDER, box, pick
from .test_round8_g6_cards_browser import PHONE
from .test_row_menus_browser import browser, rows
from .test_viewer_menus_printings_browser import at, grow, picker, site
from .waits import expect, poll, redrawn, settled

__all__ = ["browser", "rows", "site"]

INFO = ".cardview .info"


def opened(page) -> None:
    page.locator("[data-card]").nth(3).evaluate("(e) => e.click()")
    page.locator(f"{INFO} .more").wait_for()
    redrawn(page)


def test_the_replies_stand_clear_of_the_last_activity(browser, rows) -> None:
    with at(browser, rows, "/forum/Archidekt/General", 940, 800) as page:
        settled(page)
        gap = page.evaluate(
            """() => { const row = document.querySelector('.fm-threads a.tr');
              const words = (q) => { const r = document.createRange();
                r.selectNodeContents(row.querySelector(q)); return r.getBoundingClientRect(); };
              return words('.fm-last .cv').left - words('.fm-n .cv').right; }"""
        )
        assert 20 <= gap <= 30


def test_the_way_to_archidekt_stands_on_one_line_on_a_small_phone(browser, rows) -> None:
    with at(browser, rows, "/forum/thread/700001", 360, 800, **PHONE) as page:
        grow(page)
        settled(page)
        opens = page.locator(".fm .ui-head .acts .btn", has_text="Open on Archidekt")
        assert opens.bounding_box()["height"] <= 72


@pytest.mark.parametrize("height", range(600, 760, 12))
def test_the_viewer_never_ends_exactly_under_a_row(browser, rows, height: int) -> None:
    with at(browser, rows, "/decks/42", 1280, height) as page:
        opened(page)
        ends = page.evaluate(
            """(q) => { const s = document.querySelector(q), end = s.getBoundingClientRect().bottom;
              if (s.scrollHeight <= s.clientHeight + 1) return null;
              return [...s.querySelectorAll('button, .btn, p, .more > a')].filter((x) => {
                const r = x.getBoundingClientRect();
                return r.height > 8 && r.top < end - 12 && r.bottom > end + 1; }).length; }""",
            INFO,
        )
        assert ends is None or ends > 0


def test_a_card_scryfall_does_not_know_offers_nothing_that_leads_nowhere(browser, rows) -> None:
    with at(browser, rows, "/decks") as page:
        page.route(
            "**/cards/api/**",
            lambda r: r.fulfill(
                status=404,
                content_type="application/json",
                body='{"ok": false, "error": "not_found", "message": "Scryfall does not know this card"}',
            ),
        )
        page.evaluate(
            """() => { const b = document.createElement('button'); b.textContent = 'Watch this card';
              window.MtgCardView.open({ name: 'Nobody Knows Me' }, [b]); }"""
        )
        expect(page.locator("#cardview-unknown")).to_contain_text("Scryfall has no page, no rulings")
        for words in ("Rulings", "Scryfall", "Watch this card"):
            row = page.locator(f"{INFO} :is(a, button)", has_text=words).first
            assert row.get_attribute("aria-disabled") == "true", words
            assert row.get_attribute("aria-describedby") == "cardview-unknown", words
            assert row.get_attribute("href") is None, words
        assert page.locator("#cardview-unknown").count() == 1


def test_a_large_picture_that_fails_says_so_and_keeps_its_name_for_screen_readers(browser, site) -> None:
    with at(browser, site, "/decks/42", 1280, 800) as page:
        picker(page, ", deck: true")
        page.locator(".pptile").first.wait_for()
        page.locator(".pptile").nth(1).evaluate("(e) => e.click()")
        page.locator(".ppbig img").first.evaluate("(e) => { e.src = '/static/no-such-picture.jpg'; }")
        failed = page.locator(".ppbig .img-fallback")
        expect(failed).to_have_text("Image unavailable")
        assert "printing" in failed.get_attribute("aria-label")


def test_the_warning_that_nothing_brings_a_deck_back_is_in_view_above_its_field(browser, rows) -> None:
    for big in (False, True):
        with at(browser, rows, BREWS, 360, 780, **PHONE) as page:
            if big:
                grow(page)
            pick(page, DECK, "Delete")
            box(page).locator("#mb-typed").wait_for()
            seen = """() => { const b = document.querySelector('.mtgbox-scrim .mtgbox .body');
              const t = [...b.querySelectorAll('p')].map((p) => p.lastChild)
                .find((n) => n && n.nodeType === 3 && n.data.includes('Archidekt has no undo'));
              const r = document.createRange(), at = t.data.indexOf('Archidekt has no undo');
              r.setStart(t, at); r.setEnd(t, t.length); const q = r.getBoundingClientRect();
              const f = document.querySelector('#mb-typed').getBoundingClientRect();
              const s = b.getBoundingClientRect(), h = b.closest('.mtgbox').querySelector('.bh, h2')
                .getBoundingClientRect();
              return q.top >= Math.max(s.top, h.bottom) - 1 && f.bottom <= innerHeight; }"""
            poll(page, lambda seen=seen, page=page: page.evaluate(seen))


def test_all_pictures_in_the_rows_of_the_viewer_are_orange(browser, rows) -> None:
    with at(browser, rows, "/decks") as page:
        page.evaluate(
            """() => window.MtgCardView.open({ name: 'Sol Ring', text: 'x' },
              [window.MtgBox.button('Add to deck', 'btn', null, { icon: 'plus' })])"""
        )
        drawn = page.locator(".cardview .acts svg")
        drawn.wait_for()
        want = page.evaluate(
            """() => { const e = document.createElement('i'); e.style.color = 'var(--orange-text)';
              document.querySelector('.cardview').append(e); return getComputedStyle(e).color; }"""
        )
        assert drawn.evaluate("(e) => getComputedStyle(e).color") == want


@pytest.mark.parametrize("name", ["Delete", "Compare", "Rename"])
@pytest.mark.parametrize(("width", "height"), [(360, 640), (480, 700)])
def test_a_box_keeps_no_focus_out_of_sight(browser, rows, name: str, width: int, height: int) -> None:
    with at(browser, rows, "/decks/42", width, height, **PHONE) as page:
        grow(page)
        page.locator(".banner .deckmenu:visible, .banner .controls button:visible").last.click()
        page.locator(".ctxmenu [role=menuitem]", has_text=name).first.click()
        page.locator(".mtgbox:visible").wait_for()
        settled(page)
        seen = page.evaluate(
            """() => { const x = document.activeElement, p = x.closest('.mtgbox');
              const r = x.getBoundingClientRect();
              const acts = p.querySelector('.acts'), pinned = getComputedStyle(acts).position === 'sticky';
              const low = pinned ? acts.getBoundingClientRect().top : p.getBoundingClientRect().bottom;
              return [x === p || (r.top + r.bottom) / 2 <= low, x.tagName, x.id, r.top, r.bottom, low,
                p.className]; }"""
        )
        assert seen[0], seen


def test_an_opened_price_history_shows_that_more_follows(browser, site) -> None:
    ends = {}
    with at(browser, site, "/decks/42", 1280, 700) as page:
        for height in range(600, 800, 20):
            page.set_viewport_size({"width": 1280, "height": height})
            opened(page)
            page.locator(f"{INFO} button", has_text="Price history").first.click()
            settled(page)
            redrawn(page)
            ends[height] = page.evaluate(
                """() => { const s = document.querySelector('.cardview .info');
                  const more = s.scrollHeight - s.scrollTop - s.clientHeight;
                  const end = s.getBoundingClientRect().bottom;
                  return more <= 1 || window.MtgBox.overRow(s, end) <= 1 ? 0 : Math.round(more); }"""
            )
            page.keyboard.press("Escape")
            redrawn(page)
    assert not any(ends.values()), ends


@pytest.mark.parametrize("row", [DECK, FOLDER])
def test_a_box_that_loads_keeps_no_focus_out_of_sight(browser, rows, row: str) -> None:
    with at(browser, rows, BREWS if row == DECK else "/decks", 360, 640, **PHONE) as page:
        grow(page)
        pick(page, row, "Delete")
        box(page).locator("#mb-typed").wait_for(state="attached")
        settled(page)
        redrawn(page)
        seen = page.evaluate(
            """() => { const x = document.activeElement, p = x.closest('.mtgbox').getBoundingClientRect();
              const r = x.getBoundingClientRect();
              return [x.matches('.mtgbox') || (r.top + r.bottom) / 2 <= p.bottom, x.id, r.top, p.bottom]; }"""
        )
        assert seen[0], seen


@pytest.mark.parametrize(("width", "height"), [(360, 640), (412, 860)])
def test_export_keeps_its_height_when_the_text_comes(browser, rows, width: int, height: int) -> None:
    with at(browser, rows, BREWS, width, height, **PHONE) as page:
        held: list = []
        page.route("**/export", lambda r: held.append(r))
        pick(page, DECK, "Export")
        poll(page, lambda: bool(held))
        settled(page)
        before = box(page).bounding_box()["height"]
        held[0].continue_()
        box(page).locator("textarea").wait_for()
        settled(page)
        assert abs(box(page).bounding_box()["height"] - before) <= 2
