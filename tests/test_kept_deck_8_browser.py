from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager

import pytest

from .kept_browser import borrowed, one_browser  # noqa: F401
from .test_kept_deck_4_browser import deck_page, edit_log
from .test_kept_deck_5_browser import add_twin, menu_of, pick, row, saved
from .test_printing_picker_browser import Server, _chromium, _page, server
from .test_pull_holds_browser import MAY, STUB
from .waits import expect, frame, open_page, poll, reload_page, settled

pytest.importorskip("playwright")

__all__ = ["server"]

MENU = ".ctxmenu[role=menu]"

TOUCH = """([c, type, x, y]) => {
  const at = new Touch({identifier: 1, target: c, clientX: x, clientY: y});
  c.dispatchEvent(new TouchEvent(type, {bubbles: true, cancelable: true,
    touches: type === 'touchend' ? [] : [at], changedTouches: [at]}));
}"""

MENU_PRESS = """c => !c.dispatchEvent(new MouseEvent('contextmenu',
  {bubbles: true, cancelable: true, clientX: 200, clientY: 200}))"""

DRAG = """([c, type]) => c.dispatchEvent(
  new DragEvent(type, {bubbles: true, cancelable: true, dataTransfer: new DataTransfer()}))"""

NO_HINT_STORAGE = """(() => {
  for (const name of ['getItem', 'setItem']) {
    const real = Storage.prototype[name];
    Storage.prototype[name] = function (key, ...rest) {
      if (String(key).startsWith('mtg.movehint')) throw new DOMException('refused', 'SecurityError');
      return real.call(this, key, ...rest);
    };
  }
})()"""


@contextmanager
def touch_page(server: Server, query: str = "?view=text", width: int = 900, init: str = "") -> Iterator:

    _chromium()
    sid = server.sign_in_and_link()
    with borrowed() as p:
        browser, page, errors = _page(p, server, sid, width, touch=True)
        if init:
            page.add_init_script(init)
        open_page(page, f"{server.base}/decks/42{query}")
        yield page, errors
        browser.close()


def centre(card) -> tuple[float, float]:
    card.scroll_into_view_if_needed()
    box = card.bounding_box()
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


def hold_finger(card) -> tuple[float, float]:
    x, y = centre(card)
    card.page.evaluate(TOUCH, [card.element_handle(), "touchstart", x, y])
    expect(card).to_have_class(re.compile(r"\bheld\b"))
    return x, y


def test_an_open_menu_that_grows_moves_up_to_show_it_before_it_scrolls(server: Server) -> None:
    with deck_page(server) as (page, errors):
        page.set_viewport_size({"width": 1280, "height": 1600})
        card = row(page, "Cultivate")
        card.evaluate(
            "c => c.dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, cancelable: true,"
            " clientX: 200, clientY: window.innerHeight - 40}))"
        )
        menu = page.locator(MENU)
        menu.wait_for()
        before = menu.bounding_box()
        pick(menu, "Move to")
        after = menu.bounding_box()
        assert after["height"] > before["height"] + 20
        assert after["y"] < before["y"] - 20
        assert after["y"] + after["height"] <= 1600
        assert errors == []


def test_androids_long_press_opens_no_menu_while_a_finger_is_moving_a_card(server: Server) -> None:
    with touch_page(server) as (page, errors):
        card = page.locator(".deckview .row[data-card='Cultivate']").first
        x, y = hold_finger(card)
        page.evaluate(TOUCH, [card.element_handle(), "touchmove", x + 30, y + 30])
        expect(page.locator(".dragghost")).to_have_count(1)
        expect(page.locator(MENU)).to_have_count(0)
        card.evaluate(MENU_PRESS)
        assert page.locator(MENU).count() == 0
        page.evaluate(TOUCH, [card.element_handle(), "touchcancel", x + 30, y + 30])
        settled(page)
        row(page, "Forest").evaluate(MENU_PRESS)
        expect(page.locator(MENU)).to_have_count(1)


def test_a_press_on_a_toasts_button_leaves_the_card_menu_open(server: Server) -> None:
    with deck_page(server) as (page, errors):
        menu = menu_of(page, row(page, "Cultivate"))
        menu.locator(".qtyrow .step").nth(1).click()
        close = saved(page).locator("button").last
        close.dispatch_event("pointerdown")
        assert page.locator(MENU).count() == 1
        page.locator("h1").first.dispatch_event("pointerdown")
        expect(page.locator(MENU)).to_have_count(0)


def test_a_list_inside_the_menu_scrolls_without_closing_it(server: Server) -> None:
    with deck_page(server) as (page, errors):
        page.set_default_timeout(5000)
        page.set_viewport_size({"width": 1280, "height": 300})
        menu = menu_of(page, row(page, "Cultivate"))
        pick(menu, "Move to")
        assert menu.evaluate("m => m.scrollHeight > m.clientHeight")
        menu.evaluate(
            "m => new Promise(r => { m.addEventListener('scroll', () => r(), {once: true});"
            " m.scrollTop = m.scrollTop > 0 ? 0 : 40; })"
        )
        frame(page)
        assert menu.count() == 1


def test_a_scroll_that_ended_just_before_the_menu_opened_does_not_close_it(server: Server) -> None:
    with deck_page(server) as (page, errors):
        page.set_viewport_size({"width": 1280, "height": 400})
        row(page, "Cultivate").evaluate(
            "c => { window.scrollBy(0, 60); c.dispatchEvent(new MouseEvent('contextmenu',"
            " {bubbles: true, cancelable: true, clientX: 100, clientY: 100})); }"
        )
        frame(page)
        assert page.evaluate("() => window.scrollY") > 0
        assert page.locator(MENU).count() == 1
        page.evaluate("() => window.scrollBy(0, 60)")
        expect(page.locator(MENU)).to_have_count(0)


def test_a_mouse_drag_the_browser_never_finished_leaves_card_taps_working(server: Server) -> None:
    with deck_page(server) as (page, errors):
        card = row(page, "Cultivate")
        page.evaluate(DRAG, [card.element_handle(), "dragstart"])
        assert "dragging" in card.get_attribute("class")
        row(page, "Sol Ring").click()
        page.locator(".cardview.open").wait_for(timeout=3000)
        assert "dragging" not in card.get_attribute("class")


def test_the_click_that_follows_a_drop_opens_nothing_but_a_later_one_does(server: Server) -> None:
    with deck_page(server) as (page, errors):
        card = row(page, "Cultivate")
        card.evaluate(
            "c => { for (const t of ['dragstart', 'dragend']) c.dispatchEvent(new DragEvent(t,"
            " {bubbles: true, cancelable: true, dataTransfer: new DataTransfer()})); c.click(); }"
        )
        frame(page)
        assert page.locator(".cardview").count() == 0
        card.click()
        page.locator(".cardview.open").wait_for(timeout=3000)


def test_a_browser_that_refuses_the_drags_data_still_drags_without_an_error(server: Server) -> None:
    with deck_page(server) as (page, errors):
        sent = edit_log(page)
        card = row(page, "Cultivate")
        was = card.evaluate("c => c.closest('.stack').dataset.group")
        to = card.evaluate(
            "c => { const to = [...document.querySelectorAll('#cards .stack')].find(s =>"
            " s !== c.closest('.stack') && !['Commander', 'Maybeboard'].includes(s.dataset.group));"
            " const dt = new DataTransfer();"
            " dt.setData = () => { throw new DOMException('refused'); };"
            " const go = (on, t) => on.dispatchEvent(new DragEvent(t,"
            " {bubbles: true, cancelable: true, dataTransfer: dt}));"
            " go(c, 'dragstart'); go(to, 'dragover'); go(to, 'drop'); go(c, 'dragend');"
            " return to.dataset.group; }"
        )
        saved(page)
        assert to != was
        assert [e["changes"][0]["category"] for e in sent] == [to]
        assert errors == []


def test_select_cards_undo_and_redo_share_the_toolbars_add_row(server: Server) -> None:
    with deck_page(server) as (page, errors):
        menu_of(page, row(page, "Cultivate")).locator(".qtyrow .step").nth(1).click()
        page.keyboard.press("Escape")
        expect(page.locator(".histtools button", has_text="Undo")).to_be_visible()
        add = page.locator(".toolbar .addways").bounding_box()
        middle = add["y"] + add["height"] / 2
        for sel in (".pickstart", ".histtools"):
            box = page.locator(sel).bounding_box()
            assert box["y"] < middle < box["y"] + box["height"], sel


def choose(page, *names: str) -> None:
    page.locator(".pickstart").click()
    for name in names:
        for card in page.locator(f".deckview .row[data-card='{name}']").all():
            card.click()


def tag(page, name: str, colour: str) -> None:
    page.locator(".bulktools button", has_text="Color tag").click()
    page.locator("input[aria-label='Tag name']").fill(name)
    page.locator("input[aria-label='Tag color']").fill(colour)
    page.locator("button", has_text="Apply tag").click()


def bulk(page, label: str, value: str) -> None:
    page.locator(f"select[aria-label='{label}']").evaluate(
        "(s, v) => { s.value = v; s.dispatchEvent(new Event('change', {bubbles: true})); }", value
    )


def offers_undo(page) -> bool:
    return saved(page).locator("button", has_text="Undo").count() > 0


def label_rows(server: Server, name: str, *labels: str) -> None:
    rows = [c for c in server.ark.decks[42]["cards"] if c["card"]["oracleCard"]["name"] == name]
    for card, label in zip(rows, labels, strict=True):
        card["label"] = label


@pytest.mark.parametrize(
    ("second", "offered"),
    [("Want,#f47373", False), ("Have,#37d67a", True)],
    ids=["rows-tagged-differently-offer-no-undo", "rows-tagged-alike-offer-undo"],
)
def test_a_tag_undo_is_offered_only_when_every_row_in_the_zone_had_the_same_tag(
    server: Server, second: str, offered: bool
) -> None:
    add_twin(server, "Cultivate", "Draw")
    label_rows(server, "Cultivate", "Have,#37d67a", second)
    with deck_page(server) as (page, errors):
        choose(page, "Cultivate")
        tag(page, "Trade", "#2ccce4")
        assert offers_undo(page) is offered


def test_a_card_already_carrying_exactly_the_tag_is_not_sent(server: Server) -> None:
    label_rows(server, "Cultivate", "Have,#37d67a")
    with deck_page(server) as (page, errors):
        sent = edit_log(page)
        choose(page, "Cultivate")
        tag(page, "Have", "#37d67a")
        expect(page.locator(".bulkbar .status")).not_to_be_empty()
        assert sent == []
        page.locator(".deckview .row[data-card='Forest']").first.click()
        page.locator("button", has_text="Apply tag").click()
        saved(page)
        assert [[c["card_name"] for c in e["changes"]] for e in sent] == [["Forest"]]


@pytest.mark.parametrize(
    ("names", "offered"),
    [(("Sol Ring", "Cultivate"), False), (("Cultivate", "Forest"), True)],
    ids=["one-step-cannot-go-back-so-no-undo", "every-step-goes-back-so-undo"],
)
def test_a_bulk_move_offers_undo_only_when_every_step_can_be_put_back(
    server: Server, names: tuple[str, str], offered: bool
) -> None:
    with deck_page(server) as (page, errors):
        page.locator(".pickstart").click()
        for name in names:
            row(page, name).click()
        bulk(page, "Move the selected cards to a category", "Maybeboard")
        assert offers_undo(page) is offered


def test_a_finish_is_never_sent_for_a_maybeboard_row(server: Server) -> None:
    server.ark.add_side_row(42, "Opt")
    with deck_page(server) as (page, errors):
        sent = edit_log(page)
        page.locator(".pickstart").click()
        row(page, "Opt", "side").click()
        bulk(page, "Set the finish of the selected cards", "foil")
        expect(page.locator(".bulkbar .status")).to_contain_text("maybeboard")
        assert sent == []
        row(page, "Cultivate").click()
        bulk(page, "Set the finish of the selected cards", "foil")
        saved(page)
        assert [[c["card_name"] for c in e["changes"]] for e in sent] == [["Cultivate"]]


@pytest.mark.parametrize(
    ("second", "offered"),
    [("Foil", False), ("Normal", True)],
    ids=["copies-in-two-finishes-offer-no-undo", "copies-in-one-finish-offer-undo"],
)
def test_a_finish_undo_is_offered_only_when_all_copies_of_the_name_had_the_same_finish(
    server: Server, second: str, offered: bool
) -> None:
    add_twin(server, "Cultivate", "Draw", second)
    with deck_page(server) as (page, errors):
        choose(page, "Cultivate")
        bulk(page, "Set the finish of the selected cards", "etched")
        assert offers_undo(page) is offered


def test_the_more_button_never_wraps_onto_a_line_without_view_at_large_text(server: Server) -> None:
    with deck_page(server) as (page, errors):
        page.evaluate("() => { document.documentElement.style.fontSize = '150%'; }")
        apart = []
        for width in range(360, 600, 20):
            page.set_viewport_size({"width": width, "height": 800})
            frame(page)
            view = page.locator(".toolbar .viewbtn").bounding_box()
            more = page.locator(".toolbar .toolmore").bounding_box()
            if abs(view["y"] - more["y"]) > 4:
                apart.append(width)
        assert apart == []


def test_the_move_hint_shows_on_the_first_three_deck_visits_and_stays_through_a_reload(
    server: Server,
) -> None:
    with touch_page(server, width=390) as (first, errors):
        url = first.url
        hint = ".movehint"
        assert first.locator(hint).count() == 1
        for visit in (2, 3):
            page = first.context.new_page()
            open_page(page, url)
            assert page.locator(hint).count() == 1, visit
        reload_page(page)
        assert page.locator(hint).count() == 1
        fourth = first.context.new_page()
        open_page(fourth, url)
        assert fourth.locator(hint).count() == 0


def test_a_private_window_that_refuses_storage_still_shows_the_move_hint(server: Server) -> None:
    with touch_page(server, width=390, init=NO_HINT_STORAGE) as (page, errors):
        assert page.locator(".movehint").count() == 1
        assert page.locator(".toolbar .viewbtn").count() == 1
        assert errors == []


LOOK = """c => [c, ...c.querySelectorAll('*')].map(e => { const s = getComputedStyle(e);
  return [e.tagName, e.offsetWidth, e.offsetHeight, s.display, s.objectFit, s.position, s.fontSize]; })"""


def test_the_copy_under_a_dragging_finger_keeps_the_cards_own_look(server: Server) -> None:
    with touch_page(server, "?view=grid") as (page, errors):
        card = page.locator(".deckview .c[data-card='Cultivate']").first
        card.scroll_into_view_if_needed()
        look = card.evaluate(LOOK)
        x, y = hold_finger(card)
        page.evaluate(TOUCH, [card.element_handle(), "touchmove", x + 30, y + 30])
        assert page.locator(".dragghost .c").evaluate(LOOK) == look


def test_a_drop_lands_on_the_stack_under_the_finger_even_before_the_last_slide_is_drawn(
    server: Server,
) -> None:
    with touch_page(server, width=1200) as (page, errors):
        sent = edit_log(page)
        card = page.locator(".deckview .row[data-card='Cultivate']").first
        x, y = hold_finger(card)
        to = card.evaluate(
            "(c, a) => { const touch = new Function('return ' + a.touch)();"
            " touch([c, 'touchmove', a.x + 20, a.y]);"
            " const skip = ['Commander', 'Maybeboard', c.closest('.stack').dataset.group];"
            " for (const s of document.querySelectorAll('#cards .stack')) {"
            "   if (skip.includes(s.dataset.group)) continue;"
            "   const r = s.getBoundingClientRect(), tx = r.left + r.width / 2, ty = r.top + 15;"
            "   const under = document.elementFromPoint(tx, ty);"
            "   if (ty > 80 && ty < innerHeight - 80 && under && under.closest('.stack') === s) {"
            "     for (const t of ['touchmove', 'touchend']) touch([c, t, tx, ty]);"
            "     return s.dataset.group; } }"
            " return null; }",
            {"touch": TOUCH, "x": x, "y": y},
        )
        assert to
        poll(page, lambda: len(sent) == 1)
        assert sent[0]["changes"][0]["category"] == to


def add_category(page, name: str) -> None:
    page.locator(".stack:has(.row[data-card='Cultivate']) .stackhead .kebab").click()
    page.locator(MENU).locator("[role=menuitem]", has_text="Add category").click()
    page.locator("input#catname").fill(name)
    page.locator("input#catname").press("Enter")
    saved(page, "Added")


def test_pull_to_refresh_waits_for_a_category_save(server: Server) -> None:
    with deck_page(server, init=STUB) as (page, errors):
        held: list = []
        page.route("**/decks/42/categories", lambda r: held.append(r))
        page.locator(".stack[data-group='Commander'] .stackhead .kebab").click()
        page.locator(MENU).locator("[role=menuitemcheckbox]", has_text="In price").click()
        poll(page, lambda: len(held) == 1)
        expect(page.locator(MENU)).to_have_count(0)
        settled(page)
        page.evaluate("() => window.scrollTo(0, 0)")
        assert page.evaluate(MAY) is False
        held[0].fulfill(json={"ok": False, "message": "Archidekt refused it."})
        page.locator(".deck-toast.error").wait_for(timeout=8000)
        page.evaluate("() => window.scrollTo(0, 0)")
        page.wait_for_function(MAY, timeout=8000)


def test_a_new_empty_category_gets_a_stack_to_move_cards_into(server: Server) -> None:
    with deck_page(server) as (page, errors):
        add_category(page, "Zz Spare")
        assert page.locator(".stack[data-group='Zz Spare']").is_visible()
        assert page.locator(".stack[data-group='Zz Spare'] .row").count() == 0
