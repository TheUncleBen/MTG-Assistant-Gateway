from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path

import pytest

import mtg_gateway
from mtg_gateway.clickguard import guarded_form
from mtg_gateway.deckpage import deck_saving_html

from .test_kept_cardview_browser import _page, browser, site
from .waits import expect, frame, open_page, poll, resize, settled

pytest.importorskip("playwright")

__all__ = ["browser", "site"]

STATIC = Path(mtg_gateway.__file__).parent / "static"
ORIGIN = "http://guard.test"

FORM = guarded_form(hidden={}, buttons=[("go", "Approve", "btn")])
TAB_FORM = guarded_form(
    hidden={}, buttons=[("go", "Approve", "btn")], tab_reachable=True, extra="<input name='note' id='note'>"
)

COUNT_SENDS = (
    "<script>window.__sent = 0; addEventListener('submit', e => {"
    " if (!e.defaultPrevented) window.__sent++; e.preventDefault(); });</script>"
)

PINNED = (
    "body{margin:0}.apply .choice{position:fixed;left:0;right:0;bottom:0}"
    ".apply form.tall .choice{position:static}.guard-hint{height:200px;margin:0}"
    ".guard-hint[hidden]{display:none}button{height:40px}"
)
PANEL = (
    "body{margin:0}.ui-drawer{height:600px;overflow:hidden;position:relative}ul{margin:0;padding:0}"
    ".apply .choice{position:sticky;bottom:0;height:150px}.apply form.tall .choice{position:static}"
    ".guard-hint{display:none}li{list-style:none;display:block}"
)


def _panel(first: int, after: str = "") -> str:
    return (
        "<div class='ui-drawer'><div class='apply'><ul class='changes'>"
        f"<li id='first' style='height:{first}px'>"
        f"A change</li></ul>{FORM}</div></div>{after}"
    )


def _serve(ctx, body: str, css: str = "") -> None:
    html = f"<!doctype html><meta charset='utf-8'><style>{css}</style>{body}"

    def answer(route) -> None:
        path = route.request.url.removeprefix(ORIGIN)
        if path.startswith("/static/"):
            script = STATIC / path[8:].partition("?")[0]
            route.fulfill(content_type="text/javascript", body=script.read_text())
        else:
            route.fulfill(content_type="text/html", body=html)

    ctx.route(f"{ORIGIN}/**", answer)


@pytest.fixture
def small(browser) -> Iterator:
    made = []

    def make(body: str, css: str = "", *, clock: bool = False, **kw):
        kw.setdefault("viewport", {"width": 800, "height": 600})
        ctx = browser.new_context(**kw)
        made.append(ctx)
        _serve(ctx, body, css)
        page = ctx.new_page()
        if clock:
            page.clock.install()
        open_page(page, f"{ORIGIN}/")
        return page

    try:
        yield make
    finally:
        for ctx in made:
            ctx.close()


def _approve(page):
    return page.locator("form.guarded button[data-guard]")


def _unlock(page) -> None:
    page.mouse.move(5, 5)
    page.clock.run_for(2000)
    expect(_approve(page)).not_to_have_attribute("aria-disabled", "true")
    expect(_approve(page)).to_be_enabled()


def test_the_buttons_stay_locked_until_a_moment_after_the_first_movement_however_long_the_page_stood(
    small,
) -> None:
    page = small(FORM, clock=True)
    page.clock.run_for(5000)
    expect(_approve(page)).to_be_disabled()
    page.mouse.move(5, 5)
    page.clock.run_for(150)
    expect(_approve(page)).to_be_disabled()
    page.clock.run_for(600)
    expect(_approve(page)).to_be_enabled()


def test_loading_the_guard_a_second_time_does_not_lock_an_unlocked_page_again(small) -> None:
    page = small(FORM, clock=True)
    _unlock(page)
    locked = page.evaluate(
        """() => new Promise(done => {
          const s = document.createElement('script');
          s.src = '/static/clickguard.js?again';
          s.onload = () => done(document.querySelector('form.guarded button[data-guard]').disabled);
          document.body.appendChild(s);
        })"""
    )
    assert locked is False


def test_a_locked_button_of_a_list_form_keeps_its_place_in_the_tab_order(small) -> None:
    page = small(TAB_FORM, clock=True)
    page.keyboard.press("Tab")
    assert page.evaluate("() => document.activeElement.textContent.trim()") == "Approve"
    expect(_approve(page)).to_have_attribute("aria-disabled", "true")


def test_a_submit_that_presses_no_button_is_refused_while_locked(small) -> None:
    page = small(COUNT_SENDS + TAB_FORM, clock=True)
    send = "() => document.querySelector('form.guarded').requestSubmit()"
    page.evaluate(send)
    page.locator("#note").press("Enter")
    assert page.evaluate("() => window.__sent") == 0
    _unlock(page)
    page.evaluate(send)
    assert page.evaluate("() => window.__sent") == 1


def test_an_apply_button_that_arrives_after_the_script_is_still_unlocked(small) -> None:
    page = small("<div class='ui-box'></div><script src='/static/clickguard.js'></script>", clock=True)
    page.evaluate(
        "() => { document.querySelector('.ui-box').innerHTML = '<button data-guard disabled>Apply</button>';"
        " window.MtgGuard.restart(); }"
    )
    button = page.locator(".ui-box button")
    expect(button).to_be_disabled()
    page.mouse.move(5, 5)
    page.clock.run_for(2000)
    expect(button).to_be_enabled()


def test_the_click_of_the_unlocking_touch_never_approves_however_late_it_arrives(small) -> None:
    page = small(COUNT_SENDS + FORM, clock=True, has_touch=True)
    touch = "() => document.body.dispatchEvent(new Event('touchstart', {bubbles: true}))"
    click = "() => { document.querySelector('form.guarded button').click(); return window.__sent; }"
    page.evaluate(touch)
    page.clock.run_for(3000)
    expect(_approve(page)).to_be_enabled()
    assert page.evaluate(click) == 0
    page.evaluate(touch)
    assert page.evaluate(click) == 1


def _tall(page) -> bool:
    for _ in range(3):
        frame(page)
    return page.evaluate("() => document.querySelector('form.guarded').classList.contains('tall')")


def test_buttons_moved_into_the_page_stay_there_after_unlocking_until_the_width_changes(small) -> None:
    page = small(f"<div class='apply'>{FORM}</div>", PINNED)
    assert _tall(page)
    page.mouse.move(5, 5)
    expect(_approve(page)).to_be_enabled()
    expect(page.locator(".guard-hint")).to_be_hidden()
    assert _tall(page)
    resize(page, {"width": 700, "height": 600})
    poll(page, lambda: not _tall(page))


def test_a_phones_address_bar_sliding_away_does_not_move_the_buttons(small) -> None:
    page = small(f"<div class='apply'>{FORM}</div>", PINNED)
    assert _tall(page)
    resize(page, {"width": 800, "height": 900})
    page.wait_for_function("() => innerHeight === 900")
    assert _tall(page)
    resize(page, {"width": 799, "height": 900})
    poll(page, lambda: not _tall(page))


@pytest.mark.parametrize(
    "first,moved", [(500, True), (300, False)], ids=["it-would-be-covered", "it-ends-above-the-buttons"]
)
def test_side_panel_buttons_are_unpinned_only_where_they_would_cover_the_first_change(
    small, first: int, moved: bool
) -> None:
    page = small(_panel(first), PANEL)
    assert _tall(page) is moved


def test_text_that_grows_later_in_the_side_panel_moves_the_buttons_off_the_first_change(small) -> None:
    page = small(_panel(300), PANEL)
    assert not _tall(page)
    page.evaluate("() => { document.getElementById('first').style.height = '500px'; }")
    poll(page, lambda: _tall(page))


def test_a_side_panel_that_takes_its_size_only_as_the_page_finishes_loading_is_checked_again(browser) -> None:
    ctx = browser.new_context(viewport={"width": 800, "height": 600})
    try:
        _serve(ctx, _panel(300, "<img src='/late.png' alt=''>"), PANEL)
        held: list = []
        ctx.route(f"{ORIGIN}/late.png", lambda route: held.append(route))
        page = ctx.new_page()
        with page.expect_request(f"{ORIGIN}/late.png"):
            page.goto(f"{ORIGIN}/", wait_until="commit")
        page.wait_for_function("() => window.MtgGuard")
        assert not _tall(page)
        page.evaluate("() => { document.querySelector('.ui-drawer').style.height = '400px'; }")
        assert not _tall(page)
        held[0].fulfill(status=404)
        page.wait_for_load_state("load")
        poll(page, lambda: _tall(page))
    finally:
        ctx.close()


def test_a_card_name_in_either_compared_deck_opens_the_card_viewer(browser, site) -> None:
    ctx, page = _page(browser, site)
    try:
        open_page(page, f"{site[0].base}/decks/42/compare?with=43")
        cards = page.locator(".cardlink[data-card]")
        viewer = page.locator(".cardview.open h3")
        for card in (cards.first, cards.last):
            name = card.get_attribute("data-card")
            card.click()
            expect(viewer).to_contain_text(re.compile(re.escape(name[:4])))
            page.keyboard.press("Escape")
            expect(viewer).to_have_count(0)
    finally:
        ctx.close()


def test_a_page_drawn_during_a_save_loads_again_once_the_save_has_ended(browser) -> None:
    ctx = browser.new_context()
    try:
        _serve(
            ctx,
            deck_saving_html("42", 1).replace("/decks/42/busy", "/busy")
            + "<script src='/static/box.js'></script><script src='/static/deck.js'></script>",
        )
        answers = [{"busy": True, "changes": 2}, {"busy": False}]
        ctx.route(f"{ORIGIN}/busy", lambda r: r.fulfill(json=answers.pop(0) if answers else {"busy": True}))
        page = ctx.new_page()
        page.clock.install()
        loads: list[str] = []
        page.on("request", lambda r: loads.append(r.url) if r.is_navigation_request() else None)
        open_page(page, f"{ORIGIN}/")
        with page.expect_response(f"{ORIGIN}/busy"):
            page.clock.run_for(2100)
        expect(page.locator("p.saving")).to_have_text("Saving 2 changes…")
        assert len(loads) == 1
        with page.expect_navigation():
            page.clock.run_for(2100)
        assert len(loads) == 2
    finally:
        ctx.close()


FRAMES = """() => {
  window.__now = 100000;
  window.__queue = [];
  performance.now = () => window.__now;
  window.requestAnimationFrame = f => window.__queue.push(f);
  window.cancelAnimationFrame = () => {};
}"""

STEP = """([ms, times]) => {
  for (let i = 0; i < times; i++) {
    window.__now += ms;
    window.__queue.splice(0).forEach(f => f(window.__now));
  }
  return scrollY;
}"""

TOUCH = """([type, x, y]) => {
  const card = window.__card;
  const at = new Touch({identifier: 1, target: card, clientX: x, clientY: y});
  card.dispatchEvent(new TouchEvent(type, {bubbles: true, cancelable: true, touches: [at]}));
}"""


@pytest.fixture
def drag(browser, site) -> Iterator:
    server, sid = site
    ctx = browser.new_context(viewport={"width": 390, "height": 500}, has_touch=True, reduced_motion="reduce")
    ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
    ctx.route("https://cards.scryfall.io/**", lambda r: r.fulfill(status=404))
    try:
        page = ctx.new_page()
        open_page(page, f"{server.base}/decks/42?view=grid")
        settled(page)
        x, y = page.evaluate(
            "() => { window.__card = document.querySelector('#cards .c');"
            " window.__card.scrollIntoView({block: 'center'});"
            " const r = window.__card.getBoundingClientRect();"
            " document.body.insertAdjacentHTML('beforeend', '<div style=\"height:4000px\"></div>');"
            " return [r.left + r.width / 2, r.top + r.height / 2]; }"
        )
        page.evaluate(TOUCH, ["touchstart", x, y])
        page.wait_for_function("() => window.__card.classList.contains('held')")
        page.evaluate(FRAMES)
        page.evaluate(TOUCH, ["touchmove", x, 499])
        yield page
    finally:
        ctx.close()


@pytest.mark.parametrize("ms,frames", [(1000 / 60, 12), (1000 / 120, 24)], ids=["60-hz", "120-hz"])
def test_a_held_card_scrolls_the_page_as_fast_on_any_screen_rate(drag, ms: float, frames: int) -> None:
    start = drag.evaluate(STEP, [ms, 0])
    moved = drag.evaluate(STEP, [ms, frames]) - start
    assert 200 <= moved <= 260, moved


def test_edge_scrolling_stops_where_the_cards_end_and_nothing_is_left_to_drop_on(drag) -> None:
    start = drag.evaluate(STEP, [16, 0])
    end = drag.evaluate(STEP, [50, 400])
    bottom, h = drag.evaluate(
        "() => [document.getElementById('cards').getBoundingClientRect().bottom, innerHeight]"
    )
    assert end > start
    assert h - min(96, h * 0.15) - 70 <= bottom <= h, (bottom, h)


@pytest.mark.parametrize("form", [FORM, TAB_FORM])
def test_a_page_nobody_touches_is_not_changed_again_and_again(small, form: str) -> None:
    page = small(form + "<script src='/static/clickguard.js'></script>")
    changes = page.evaluate(
        "() => new Promise((done) => { let n = 0;"
        " const watch = new MutationObserver((all) => { n += all.length; });"
        " watch.observe(document, {attributes: true, childList: true, characterData: true, subtree: true});"
        " setTimeout(() => { watch.disconnect(); done(n); }, 500); })"
    )
    assert changes == 0
