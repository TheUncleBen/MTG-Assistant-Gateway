from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import pytest

from .kept_browser import borrowed, one_browser  # noqa: F401
from .test_kept_deck_4_browser import deck_page
from .test_printing_picker_browser import Server, _chromium, _page, server
from .waits import expect, frame, open_page, poll, reload_page, settled

pytest.importorskip("playwright")

__all__ = ["server"]

LIST = "**/decks/42/edhplay.json"
GO = ".edhplay-dialog .acts a"

COPY_WATCH = """(() => {
  window.__copies = [];
  const real = document.execCommand.bind(document);
  document.execCommand = (cmd, ...rest) => {
    if (cmd === 'copy') window.__copies.push(window.event ? window.event.type : 'later');
    return real(cmd, ...rest);
  };
  navigator.clipboard.writeText = () => Promise.reject(new DOMException('refused', 'NotAllowedError'));
})()"""

PRESS = """(a, keys) => {
  let prevented;
  addEventListener('click', e => { prevented = e.defaultPrevented; e.preventDefault(); }, {once: true});
  a.dispatchEvent(new MouseEvent('click', {bubbles: true, cancelable: true, ...keys}));
  return prevented;
}"""


@contextmanager
def narrow_page(server: Server) -> Iterator:

    _chromium()
    sid = server.sign_in_and_link()
    with borrowed() as p:
        browser, page, errors = _page(p, server, sid, 390, touch=True)
        open_page(page, f"{server.base}/decks/42?view=text")
        yield page, errors
        browser.close()


def open_edhplay(page) -> None:
    page.locator(".banner .decktestbtn").click()
    page.locator(".ctxmenu [role=menuitem]", has_text="Play on EDHPlay").click()
    page.locator(".edhplay-dialog").wait_for(timeout=5000)


def deck_menu(page):
    page.locator(".banner .deckmenu").click()
    menu = page.locator(".ctxmenu[role=menu]")
    menu.wait_for(timeout=3000)
    return menu


def box_item(page, label: str) -> None:
    deck_menu(page).locator("[role=menuitem]", has_text=label).click()


def test_the_deck_list_is_copied_inside_the_press_where_the_async_clipboard_is_refused(
    server: Server,
) -> None:
    with deck_page(server, init=COPY_WATCH) as (page, errors):
        page.context.route("https://edhplay.com/**", lambda r: r.fulfill(body="ok"))
        open_edhplay(page)
        expect(page.locator(f"{GO}:not([aria-disabled])")).to_have_count(1)
        page.locator(GO).click()
        note = page.locator(".edhplay-toast")
        note.wait_for()
        assert page.evaluate("() => window.__copies") == ["click"]
        assert "error" not in note.get_attribute("class")


def test_the_old_first_time_tips_mark_is_cleared_from_storage(server: Server) -> None:
    with deck_page(server) as (page, errors):
        page.evaluate("() => localStorage.setItem('mtg.edhplay.tip', '1')")
        reload_page(page)
        page.wait_for_function("() => localStorage.getItem('mtg.edhplay.tip') === null", timeout=5000)


def test_back_closing_the_edhplay_box_takes_one_step_and_stays_on_the_deck(server: Server) -> None:
    with narrow_page(server) as (page, errors):
        open_page(page, f"{server.base}/decks/42?view=grid")
        open_edhplay(page)
        page.go_back()
        expect(page.locator(".edhplay-dialog")).to_have_count(0)
        settled(page)
        assert page.url.endswith("/decks/42?view=grid")
        assert page.locator(".banner").count() == 1


def test_a_late_list_for_a_closed_box_says_nothing_in_the_one_opened_after_it(server: Server) -> None:
    with deck_page(server) as (page, errors):
        held: list = []
        page.route(LIST, lambda r: held.append(r))
        open_edhplay(page)
        poll(page, lambda: len(held) == 1)
        page.locator(".edhplay-dialog button[aria-label='Close']").click()
        open_edhplay(page)
        poll(page, lambda: len(held) == 2)
        with page.expect_response(LIST):
            held[0].fulfill(json={"ok": True, "list": "1 Opt", "left_count": 3, "left_out": "Opt"})
        frame(page)
        assert page.locator(".edhplay-dialog .notice:visible").count() == 0
        held[1].fulfill(json={"ok": True, "list": "1 Opt", "left_count": 2, "left_out": "Opt"})
        expect(page.locator(".edhplay-dialog .notice.warn")).to_have_count(1)


def test_a_ctrl_cmd_or_shift_press_opens_edhplay_as_a_plain_link(server: Server) -> None:
    with deck_page(server) as (page, errors):
        link = page.locator("a[data-edhplay]").first
        for keys in ({"ctrlKey": True}, {"metaKey": True}, {"shiftKey": True}):
            assert link.evaluate(PRESS, keys) is False, keys
            assert page.locator(".edhplay-dialog").count() == 0
        assert link.evaluate(PRESS, {}) is True
        assert page.locator(".edhplay-dialog").count() == 1


def test_no_edit_is_offered_while_a_new_decks_cards_are_still_going_in(server: Server) -> None:
    entries = [{"modifications": {"quantity": 1}} for _ in range(125)]
    making = server.app.state.gateway.decks._being_made
    making["42"] = ("user-1", {"sent_entries": 50}, entries)
    with deck_page(server) as (page, errors):
        menu = deck_menu(page)
        edits = menu.locator("[role=menuitem]", has_text="Delete deck")
        assert menu.locator("[role=menuitem]", has_text="Share").count() == 1
        assert edits.count() == 0
        making.pop("42", None)
        reload_page(page)
        page.locator(".banner[data-menu-ready]").wait_for()
        assert deck_menu(page).locator("[role=menuitem]", has_text="Delete deck").count() == 1


@pytest.mark.parametrize(
    ("owner", "offered"),
    [("alice", 1), ("amy", 0)],
    ids=["my-own-deck-offers-changes", "someone-elses-deck-offers-none"],
)
def test_items_that_change_a_deck_show_only_on_your_own_decks(
    server: Server, owner: str, offered: int
) -> None:
    server.ark.decks[42]["owner"] = {"username": owner}
    with deck_page(server) as (page, errors):
        menu = deck_menu(page)
        assert menu.locator("[role=menuitem]", has_text="Share").count() == 1
        for label in ("Rename", "Move to folder", "Deck settings", "Delete deck"):
            assert menu.locator("[role=menuitem]", has_text=label).count() == offered, label


def open_pdf_from_export(page) -> None:
    box_item(page, "Export")
    page.locator("#export [role=tab][data-tab='exp-files']").click()
    page.locator("#export .regpdf").click()
    page.locator("#pdf").wait_for(state="visible")


def test_closing_the_systems_share_sheet_leaves_no_error(server: Server) -> None:
    init = "navigator.share = () => Promise.reject(new DOMException('closed', 'AbortError'));"
    with deck_page(server, init=init) as (page, errors):
        box_item(page, "Share")
        page.locator(".mtgbox .sharerow", has_text="Share…").click()
        frame(page)
        assert errors == []


def test_the_export_box_shows_one_tabs_pane_at_a_time(server: Server) -> None:
    with deck_page(server) as (page, errors):
        box_item(page, "Export")
        box = page.locator("#export")
        box.wait_for(state="visible")
        for tab in box.locator("[role=tab][data-tab]").all():
            tab.click()
            shown = box.locator(".xpane:visible").evaluate_all("es => es.map(e => e.dataset.pane)")
            assert shown == [tab.get_attribute("data-tab")]


def test_a_signed_out_post_from_a_deck_box_is_told_in_the_sites_words_not_archidekts(
    server: Server,
) -> None:
    with deck_page(server) as (page, errors):
        page.route("**/decks/42/registration", lambda r: r.fulfill(status=401, json={}))
        open_pdf_from_export(page)
        page.locator("#pdf .acts button[type=submit]").click()
        note = page.locator("#pdf .boxnote")
        note.wait_for(state="visible")
        assert note.inner_text().strip() == page.evaluate("() => window.MtgFetch.SIGNED_OUT")


def test_enter_in_the_package_name_filter_searches_at_once_and_sends_no_form(server: Server) -> None:
    with deck_page(server) as (page, errors):
        page.locator(".toolbar .addways").click()
        page.locator(".ctxmenu [role=menuitem]", has_text="Add a package").click()
        box = page.locator("#package")
        box.wait_for(state="visible")
        box.locator("input[name=package]").fill("50")
        asked: list = []
        page.on("request", lambda r: asked.append((r.method, r.url)))
        box.locator("#dx-pkq").fill("golg")
        box.locator("#dx-pkq").press("Enter")
        poll(page, lambda: any("q=golg" in url for _m, url in asked))
        settled(page)
        assert box.is_visible()
        assert page.url.endswith("/decks/42?view=text")
        assert [url for _m, url in asked if "/decks/42/package" in url] == []
