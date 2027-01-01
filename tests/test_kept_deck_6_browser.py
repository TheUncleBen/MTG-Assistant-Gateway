from __future__ import annotations

import pytest

from .kept_browser import one_browser  # noqa: F401
from .test_kept_deck_4_browser import deck_page, edit_log
from .test_kept_deck_5_browser import (
    add_twin,
    held_edits,
    menu_of,
    pick,
    row,
    saved,
    step,
    undo_puts_back,
    whole_rows,
)
from .test_printing_picker_browser import Server, server
from .waits import expect, poll, reload_page, resize, settled, styled

pytest.importorskip("playwright")

__all__ = ["server"]

TEXT_STARTS = """es => es.map(e => {
  const t = [...e.childNodes].find(n => n.nodeType === 3 && n.textContent.trim());
  const r = document.createRange();
  r.selectNodeContents(t);
  return Math.round(r.getBoundingClientRect().left);
})"""

OPEN_MENU_AT = """(c, at) => c.dispatchEvent(new MouseEvent('contextmenu',
  {bubbles: true, cancelable: true, clientX: at[0], clientY: at[1]}))"""

SCROLL = """() => new Promise(done => {
  addEventListener('scroll', () => done(), {once: true, capture: true});
  scrollBy(0, 60);
})"""

COVERED = """() => {
  const note = document.querySelector('.deck-toast').getBoundingClientRect();
  return [...document.querySelectorAll('.ctxmenu :is(a, button, input)')].filter((e) => {
    const r = e.getBoundingClientRect();
    return r.width && r.left < note.right && r.right > note.left
      && r.top < note.bottom && r.bottom > note.top;
  }).map((e) => e.textContent.trim());
}"""

ON_TOP = """t => {
  const r = t.getBoundingClientRect();
  const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
  return hit.closest('.ctxmenu') ? 'menu' : hit.closest('.deck-toast') ? 'note' : hit.className;
}"""


def use_printing(page, card, label: str) -> None:
    pick(menu_of(page, card), "Printings")
    page.locator(".printpick.open .pptile", has_text=label).click()
    page.locator(".pppreview .ppuse").click()
    page.locator(".printpick.open").wait_for(state="detached")


def test_a_printing_change_of_one_of_two_rows_is_undone_for_that_row(server: Server) -> None:
    with deck_page(server) as (page, errors):
        card = page.locator(".deckview .row[data-card='Sol Ring'][data-finish='Normal'][data-zone='main']")
        use_printing(page, card, "SLD #1075")
        alone = saved(page, "is now SLD #1075")
        expect(alone.locator("button", has_text="Undo")).to_have_count(1)
        add_twin(server, "Sol Ring", "Ramp", "Foil")
        reload_page(page)
        before = {"Sol Ring": whole_rows(server, "Sol Ring")}
        use_printing(page, card, "SLD #1074")
        undo_puts_back(page, server, saved(page, "is now SLD #1074"), before)


def test_a_printing_picked_over_a_refused_one_is_never_sent(server: Server) -> None:
    with deck_page(server) as (page, errors):
        sent = edit_log(page)
        held = held_edits(page)
        card = row(page, "Sol Ring")
        use_printing(page, card, "SLD #1075")
        poll(page, lambda: len(held) == 1)
        use_printing(page, card, "SLD #1074")
        held[0].fulfill(json={"ok": False, "message": "No."})
        page.locator(".deck-toast.error .msg").wait_for(timeout=8000)
        step(page, row(page, "Cultivate"))
        poll(page, lambda: len(held) == 2)
        assert [e["changes"][0]["action"] for e in sent] == ["set_printing", "set_quantity"]


def test_the_viewers_count_steps_wrap_as_one_and_are_never_cut_at_200_percent_text(server: Server) -> None:
    with deck_page(server, width=360) as (page, errors):
        styled(page, "html{font-size:200% !important}")
        pick(menu_of(page, row(page, "Cultivate")), "Open card")
        ctl = page.locator(".cardview .qtyctl")
        ctl.wait_for(timeout=5000)
        settled(page)
        boxes = [ctl.locator(s).bounding_box() for s in ("button >> nth=0", ".n", "button >> nth=1")]
        middles = [b["y"] + b["height"] / 2 for b in boxes]
        assert max(middles) - min(middles) <= 2, boxes
        assert all(b["x"] >= 0 and b["x"] + b["width"] <= 360 for b in boxes), boxes


def test_the_scroll_from_closing_one_menu_never_closes_the_next(server: Server) -> None:
    with deck_page(server, clock=True) as (page, errors):
        resize(page, {"width": 1280, "height": 400})
        menu = page.locator(".ctxmenu[role=menu]")
        first, second = row(page, "Cultivate"), row(page, "Sol Ring")
        page.clock.pause_at(page.evaluate("Date.now()") / 1000 + 60)
        first.evaluate(OPEN_MENU_AT, [40, 40])
        page.keyboard.press("Escape")
        second.evaluate(OPEN_MENU_AT, [40, 40])
        page.evaluate(SCROLL)
        assert menu.count() == 1
        page.clock.run_for(1000)
        page.evaluate(SCROLL)
        expect(menu).to_have_count(0)


def test_menu_rows_with_no_icon_keep_its_width_so_their_words_line_up(server: Server) -> None:
    with deck_page(server) as (page, errors):
        page.locator("#cards template.icons").evaluate(
            "t => t.content.querySelector(\"[data-ic='user']\").remove()"
        )
        menu = menu_of(page, row(page, "Cultivate"))
        named = menu.locator("[role^=menuitem]", has_text="Mana value").or_(
            menu.locator("[role^=menuitem]", has_text="Companion")
        )
        assert named.count() == 2
        assert len(set(named.evaluate_all(TEXT_STARTS))) == 1, named.evaluate_all(TEXT_STARTS)
        pick(menu, "Finish")
        rows = menu.locator(".finsub button")
        assert rows.count() == 3 and rows.locator("svg").count() == 1
        starts = rows.evaluate_all(TEXT_STARTS)
        assert len(set(starts)) == 1, starts


def test_a_refused_watch_is_said_once_and_leaves_no_unhandled_error(server: Server) -> None:
    with deck_page(server) as (page, errors):
        page.route("**/watchlist/api/watch", lambda r: r.fulfill(json={"ok": False, "message": "Full."}))
        pick(menu_of(page, row(page, "Cultivate")), "Watch this card")
        page.locator(".deck-toast.error .msg").wait_for(timeout=8000)
        settled(page)
        assert errors == []


def test_a_note_moves_off_a_menu_opened_over_it_and_a_later_one_sits_above(server: Server) -> None:
    with deck_page(server) as (page, errors):
        step(page, row(page, "Cultivate"))
        note = saved(page)
        settled(page)
        assert note.evaluate(ON_TOP) == "note"
        box = note.bounding_box()
        at = [box["x"] + box["width"] / 2, box["y"] + box["height"] / 2]
        row(page, "Cultivate").evaluate(OPEN_MENU_AT, at)
        settled(page)
        assert note.evaluate(ON_TOP) != "menu"
        assert page.evaluate(COVERED) == []
        page.locator(".ctxmenu .qtyrow .step").nth(1).click()
        newer = page.locator(".deck-toast", has_text="Saving Cultivate")
        newer.wait_for()
        assert newer.evaluate("t => +getComputedStyle(t).zIndex") > page.locator(".ctxmenu").evaluate(
            "m => +getComputedStyle(m).zIndex"
        )
