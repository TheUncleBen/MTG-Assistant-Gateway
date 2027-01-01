from __future__ import annotations

import re

import pytest

from .test_kept_printpick_browser import answer, printing
from .test_row_menus_browser import browser, rows
from .test_viewer_menus_printings_browser import at, grow, show
from .waits import expect, open_page, poll, redrawn, settled

pytest.importorskip("playwright")

__all__ = ["browser", "rows"]

PHONE = {"has_touch": True, "is_mobile": True}
TWICE = "() => { document.documentElement.style.fontSize = '200%'; }"
PRINTS = "**/scan/api/prints?*"
PICK = """(more) => window.MtgPrintPick.open({ name: 'Sol Ring', finish: 'normal', onPick: () => {},
  onWatch: () => Promise.resolve(), ...more })"""
DRAWN = """(b) => { const d = document.createElement('i'); d.append(window.MtgMenu.icon('x'));
  const s = b.querySelector('svg');
  return !!s && s.innerHTML === d.querySelector('svg').innerHTML; }"""


@pytest.fixture(autouse=True)
def without_waiting(rows) -> None:
    rows[0].app.state.gateway.archidekt.pacer.max_per_minute = 0


def _prints(page, cards: list[dict], more: bool = False) -> None:
    page.route(PRINTS, lambda r: r.fulfill(content_type="application/json", body=answer(cards, more)))


def _picker(page, **more: object) -> None:
    page.evaluate(PICK, more)
    page.locator(".printpick.open").wait_for()


FEW = [printing("cmr", "472"), printing("lea", "270")]


def test_no_printing_is_called_missing_while_the_list_is_read(browser, rows) -> None:
    with at(browser, rows, "/decks/42?view=text") as page:
        held: list = []
        page.route(PRINTS, lambda r: held.append(r))
        _picker(page)
        poll(page, lambda: bool(held))
        search = page.locator(".printpick input[type=search]").first
        search.fill("zzz")
        page.wait_for_timeout(500)
        words = page.locator(".printpick .ppbox").inner_text()
        assert "No printing" not in words and "Looking up" in words, words
        held[0].fulfill(content_type="application/json", body=answer(FEW))


def test_a_filter_over_a_list_that_goes_on_says_so(browser, rows) -> None:
    with at(browser, rows, "/decks/42?view=text") as page:
        _prints(page, FEW, more=True)
        _picker(page)
        page.locator(".printpick .pptile").first.wait_for()
        page.locator(".printpick input[type=search]").first.fill("zzz")
        expect(page.locator(".printpick .ppbox")).to_contain_text("None of the printings loaded so far (2)")
        expect(page.locator(".printpick .ppbox")).to_contain_text("Load more to go on.")


def test_the_printings_box_speaks_and_looks_as_the_other_boxes(browser, rows) -> None:
    with at(browser, rows, "/decks/42?view=text", 360, 780, **PHONE) as page:
        _prints(page, FEW)
        _picker(page)
        pick = page.locator(".printpick")
        pick.locator(".pptile").first.wait_for()
        expect(pick.locator("h2")).to_have_text("Printings of “Sol Ring”")
        assert pick.locator(".close").first.evaluate(DRAWN)
        assert pick.locator(".ppbox").get_by_label("Sort by").count() >= 1
        filters = pick.locator(".ppfiltbtn")
        turn = "(b) => getComputedStyle(b.querySelector('.chev')).transform"
        shut = filters.evaluate(turn)
        was = filters.get_attribute("aria-expanded")
        filters.click()
        expect(filters).not_to_have_attribute("aria-expanded", was or "")
        page.wait_for_timeout(300)
        assert filters.evaluate(turn) != shut


def test_the_main_button_of_a_printing_has_its_picture(browser, rows) -> None:
    with at(browser, rows, "/decks/42?view=text") as page:
        _prints(page, FEW)
        _picker(page)
        page.locator(".printpick .pptile").first.click()
        main = page.locator(".printpick .ppacts .primary, .printpick .ppacts .btn-primary").first
        main.wait_for()
        assert main.locator("svg").count() == 1


def test_a_list_that_is_whole_keeps_the_height_it_has(browser, rows) -> None:
    with at(browser, rows, "/decks/42?view=text", 720, 845, **PHONE) as page:
        _prints(page, FEW)
        _picker(page)
        page.locator(".printpick .pptile").first.wait_for()
        expect(page.locator(".printpick .ppbox.whole")).to_have_count(1)
        assert page.locator(".ppbox").evaluate("(e) => parseFloat(e.style.getPropertyValue('--whole-h'))") > 0


def test_the_viewers_x_is_the_drawn_one_in_the_middle_of_its_circle(browser, rows) -> None:
    with at(browser, rows, "/decks/42?view=text") as page:
        show(page, {"name": "Sol Ring", "text": "{T}: Add {C}{C}."})
        x = page.locator(".cardview.open .close").first
        assert x.evaluate(DRAWN)
        off = x.evaluate(
            """(b) => { const o = b.getBoundingClientRect();
              const i = b.querySelector('svg').getBoundingClientRect();
              return [o.top + o.bottom - i.top - i.bottom, o.left + o.right - i.left - i.right]; }"""
        )
        assert max(abs(v) for v in off) <= 1.2, off


def test_a_card_watched_in_the_viewer_is_watched_in_the_menus(browser, rows) -> None:
    with at(browser, rows, "/decks/42?view=text") as page:
        show(page, {"name": "Arcane Signet", "text": "Words."})
        page.route(
            "**/watchlist/api/watch",
            lambda r: r.fulfill(json={"ok": True, "watch": {"name": "Arcane Signet", "id": "w9"}}),
        )
        page.locator(".cardview .cv-disc", has_text="Price history").click()
        page.locator(".cardview button", has_text="Watch this card").click()
        expect(page.locator(".cardview button", has_text="Watch this card")).to_have_count(0)
        page.evaluate("() => window.MtgCardView.close()")
        page.evaluate(
            "() => window.MtgCardMenu.open({ name: 'Arcane Signet', watch: {}, onOpen: () => {} }, 100, 100)"
        )
        expect(page.locator(".ctxmenu")).to_be_visible()
        rows_ = [w.strip() for w in page.locator(".ctxmenu [role=menuitem]").all_inner_texts()]
        assert "On your watchlist" in rows_ and "Watch" not in rows_, rows_


@pytest.mark.parametrize(
    ("act", "pattern", "said", "where"),
    [
        ("Add to binder", r".*/collection/api/add$", "was added to your binder.", "Open binder"),
        ("Pin", r".*/lists/pins$", "was pinned.", "Open Wants"),
    ],
)
def test_a_lost_answer_says_what_is_not_known_and_opens_the_place(
    browser, rows, act: str, pattern: str, said: str, where: str
) -> None:
    with at(browser, rows, "/decks/42?view=text") as page:
        page.route(
            re.compile(pattern),
            lambda r: r.abort("connectionreset") if r.request.method == "POST" else r.continue_(),
        )
        page.evaluate(
            """() => window.MtgCardMenu.open({ name: 'Arcane Signet', collect: true, pin: true,
              onOpen: () => {} }, 100, 100)"""
        )
        item = page.locator(".ctxmenu [role=menuitem]", has_text=act).first
        if not item.count():
            item = page.locator(".ctxmenu button", has_text=act).first
        item.click()
        toast = page.locator(".toast")
        expect(toast).to_contain_text("It is not known whether “Arcane Signet”")
        expect(toast).to_contain_text(said)
        expect(toast.locator("a", has_text=where)).to_be_visible()


def _site_search(page, good: list[bool]) -> None:
    def search(route) -> None:
        if good[0]:
            route.fulfill(json={"names": ["Sol Ring"], "complete": False})
        else:
            route.abort("connectionreset")

    page.route("**/scan/api/search*", search)


def test_enter_after_a_failed_lookup_says_so_and_tries_again(browser, rows) -> None:
    with at(browser, rows, "/decks/42") as page:
        good = [True]
        _site_search(page, good)
        field = page.locator("#quick")
        field.click()
        field.press_sequentially("sol")
        expect(page.locator(".suggest-list li[role=option]").first).to_be_visible()
        good[0] = False
        field.press_sequentially(" ri")
        page.keyboard.press("Enter")
        expect(page.locator(".toast")).to_contain_text("The suggestions could not be read.")
        good[0] = True
        page.keyboard.press("Enter")
        expect(page.locator(".toast", has_text="could not be read")).to_have_count(0)


def test_the_add_box_names_the_card_in_quotes_and_leaves_no_gap(browser, rows) -> None:
    with at(browser, rows, "/cards?q=sol+ring") as page:
        page.evaluate("() => null")
        tile = page.locator("main .kebab").first
        tile.click()
        page.locator(".ctxmenu [role=menuitem]", has_text="Add to").first.click()
        ask = page.locator(".mtgbox[role=dialog]:not([hidden])")
        expect(ask.locator("h2")).to_contain_text("Add “")
        assert (
            ask.locator("p[role=status]:visible, p.msg:visible").evaluate_all(
                "(l) => l.filter((e) => !e.textContent.trim()).length"
            )
            == 0
        )


def test_a_scrolled_name_fades_out_beside_the_x(browser, rows) -> None:
    with at(browser, rows, "/decks/42?view=text", 360, 640, **PHONE) as page:
        show(page, {"name": "Asmoranomardicadaistinaculdacar the Long", "text": "Words of a card. " * 60})
        cover = page.locator(".cardview .shut > .hold").evaluate(
            "(h) => getComputedStyle(h, '::before').backgroundImage"
        )
        assert "rgba(0, 0, 0, 0)" in cover, cover


def test_a_name_over_the_whole_width_goes_at_once_when_the_viewer_scrolls(browser, rows) -> None:
    with at(browser, rows, "/decks/42?view=text", 360, 640, **PHONE) as page:
        page.evaluate(TWICE)
        show(page, {"name": "Asmoranomardicadaistinaculdacar the Long", "text": "Words of a card. " * 60})
        height = """() => { const i = document.createElement('i');
          i.style.cssText = 'position:absolute;height:var(--gone)';
          document.querySelector('.cardview .shut > .hold').append(i);
          return i.getBoundingClientRect().height; }"""
        page.evaluate(
            """() => { const all = [...document.querySelectorAll('.cardview .box, .cardview .info')];
              const s = all.filter((e) => e.scrollHeight > e.clientHeight + 20)
                .find((e) => getComputedStyle(e).overflowY === 'auto');
              s.scrollTop = 6; }"""
        )
        redrawn(page)
        page.wait_for_timeout(200)
        assert page.evaluate(height) > 30


def test_the_forum_list_follows_its_search_words_after_back(browser, rows) -> None:
    with at(browser, rows, "/forum") as page:
        field = page.locator("main input[type=search]").first
        field.fill("general")
        page.wait_for_timeout(300)
        shown = page.locator("main .ui-table .tr:visible, main li:visible").count()
        page.evaluate("() => { document.querySelector('main input[type=search]').value = 'zzzz'; }")
        page.evaluate("() => window.dispatchEvent(new PageTransitionEvent('pageshow'))")
        page.wait_for_timeout(200)
        assert page.locator("main .ui-table .tr:visible, main li:visible").count() < shown


def test_number_fields_follow_the_theme_after_back(browser, rows) -> None:
    with at(browser, rows, "/decks") as page:
        page.evaluate(
            """() => { document.cookie = 'mtg_theme=dark; path=/';
              window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true })); }"""
        )
        expect(page.locator("meta[name=color-scheme]")).to_have_attribute("content", "dark")


def _tops(page, where: str) -> list[list[float]]:
    return page.evaluate(
        """(s) => [...document.querySelectorAll(s)].filter((e) => e.getClientRects().length)
          .map((e) => e.getBoundingClientRect()).map((r) => [r.left, r.top, r.width])""",
        where,
    )


@pytest.mark.parametrize("width", [720, 834])
def test_the_goldfish_buttons_stand_two_by_two_at_large_text(browser, rows, width: int) -> None:
    with at(browser, rows, "/decks/42/goldfish", width, 900, **PHONE) as page:
        grow(page)
        page.evaluate("() => window.dispatchEvent(new Event('resize'))")
        redrawn(page)
        settled(page)
        buttons = _tops(page, ".gf-controls > button")
        rows_ = {round(b[1]) for b in buttons}
        assert len(buttons) > 1 and len(rows_) < len(buttons), buttons


def test_select_stays_on_the_first_row_of_the_decks_bar(browser, rows) -> None:
    seen = []
    for width in (700, 720, 800, 884, 1280):
        with at(browser, rows, "/decks", width, 800) as page:
            grow(page)
            got = page.evaluate(
                """() => { const b = [...document.querySelectorAll('.spanel .rbar')]
                    .find((e) => e.getClientRects().length && e.querySelector('.cnt + .btn'));
                  const c = b.querySelector('.cnt').getBoundingClientRect(),
                    s = b.querySelector('.cnt + .btn').getBoundingClientRect();
                  return s.top < c.bottom && s.bottom > c.top; }"""
            )
            seen.append(got)
    assert seen == [True] * 5


def test_the_view_switch_of_the_binder_stands_beside_the_count(browser, rows) -> None:
    with at(browser, rows, "/collection?view=grid", 360, 780, **PHONE) as page:
        grow(page)
        got = page.evaluate(
            """() => { const b = [...document.querySelectorAll('.spanel .rbar')]
                .find((e) => e.getClientRects().length && e.querySelector('.segc'));
              const c = b.querySelector('.cnt').getBoundingClientRect(),
                s = b.querySelector('.segc').getBoundingClientRect();
              return s.top < c.bottom && s.bottom > c.top; }"""
        )
        assert got


def test_the_sort_words_start_where_every_field_starts_on_a_phone(browser, rows) -> None:
    with at(browser, rows, "/decks", 360, 780, **PHONE) as page:
        got = page.evaluate(
            """() => { const s = [...document.querySelectorAll('.spanel .rbar .sortcw .msel-btn')]
                .find((e) => e.getClientRects().length);
              const f = document.createElement('input'); document.querySelector('main').append(f);
              return [s, f].map((e) => parseFloat(getComputedStyle(e).paddingLeft)); }"""
        )
        assert abs(got[0] - got[1]) <= 1, got


def test_the_loading_ring_takes_the_place_of_the_magnifier(browser, rows) -> None:
    with at(browser, rows, "/collection") as page:
        got = page.evaluate(
            """() => { const g = document.querySelector('.ui-search > .go');
              g.setAttribute('aria-busy', 'true');
              return getComputedStyle(g.querySelector('svg.i')).display; }"""
        )
        assert got == "none"


def _ratio(one: str, two: str) -> float:
    def light(c: str) -> float:
        parts = [int(float(x)) / 255 for x in re.findall(r"[\d.]+", c)[:3]]
        r, g, b = (p / 12.92 if p <= 0.04045 else ((p + 0.055) / 1.055) ** 2.4 for p in parts)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    a, b = sorted((light(one), light(two)), reverse=True)
    return (a + 0.05) / (b + 0.05)


def test_the_magnifier_of_the_top_search_can_be_seen_on_white(browser, rows) -> None:
    with at(browser, rows, "/decks", 360, 780, color_scheme="light", **PHONE) as page:
        page.context.add_cookies([{"name": "mtg_theme", "value": "light", "url": rows[0].base}])
        open_page(page, rows[0].base + "/decks")
        page.locator("header .open-search, header .searchbtn:visible").first.click()
        page.locator(".topbar .topsearch .box input").focus()
        page.wait_for_timeout(300)
        ink, ground = page.evaluate(
            """() => { const i = document.querySelector('.topbar .topsearch .box input');
              const b = i.closest('.box'), s = b.querySelector('svg.i');
              return [getComputedStyle(s).color, getComputedStyle(b).backgroundColor]; }"""
        )
        if ground.startswith("rgba(0, 0, 0, 0"):
            ground = "rgb(255, 255, 255)"
        assert _ratio(ink, ground) >= 3, (ink, ground)
