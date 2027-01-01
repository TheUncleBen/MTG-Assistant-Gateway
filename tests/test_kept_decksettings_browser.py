from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import pytest

from .kept_browser import borrowed, one_browser  # noqa: F401
from .test_deck_extras_browser import _chromium, _link, _page, server
from .test_pull_holds_browser import MAY, STUB
from .test_suggest_browser import Server
from .waits import expect, frame, open_page, poll, settled

pytest.importorskip("playwright")

__all__ = ["server"]

SETTINGS = "**/decks/42/settings"


@contextmanager
def settings_page(server: Server, deck: int = 42, init: str = "") -> Iterator:

    sid = _link(server)
    exe = _chromium()
    with borrowed() as p:
        browser, page, errors = _page(p, server, sid, 1280, "light", exe)
        if init:
            page.add_init_script(init)
        open_page(page, f"{server.base}/decks/{deck}/settings")
        yield page, errors
        browser.close()


def templates(server: Server, *names: str) -> None:
    server.ark.account.templates["alice"] = [
        {"id": i, "name": name, "includedInDeck": True, "includedInPrice": True, "isPremier": False}
        for i, name in enumerate(names, 11)
    ]


def open_templates(page):
    page.locator("[data-box-open='tplbox']").click()
    box = page.locator("#tplbox")
    box.locator(".tree label").first.wait_for()
    return box


def offered(box) -> list[str]:
    return [t.strip() for t in box.locator(".tree label").all_inner_texts()]


def rename(page, was: str, to: str) -> None:
    field = page.locator(f"#categories input[type=text][value='{was}']")
    field.fill(to)
    field.press("Enter")


def test_templates_the_deck_already_has_are_left_out(server: Server) -> None:
    templates(server, "ramp", "Zz Fresh")
    with settings_page(server) as (page, errors):
        assert offered(open_templates(page)) == ["Zz Fresh"]


def test_a_category_name_typed_but_not_yet_saved_is_left_out_of_the_templates(server: Server) -> None:
    templates(server, "Zz Typed", "Zz Fresh")
    with settings_page(server) as (page, errors):
        page.locator("#categories input[name^='name_']").first.evaluate("i => { i.value = ' zz typed '; }")
        assert offered(open_templates(page)) == ["Zz Fresh"]


def test_a_format_put_back_by_a_restored_draft_sets_the_bracket_to_match(server: Server) -> None:
    with settings_page(server) as (page, errors):
        bracket = page.locator("#edh_bracket")
        assert bracket.is_enabled()
        page.locator("#deck_format").evaluate(
            "s => { s.value = [...s.options].find(o => o.value !== 'commander').value;"
            " s.dispatchEvent(new Event('input', {bubbles: true})); }"
        )
        assert bracket.is_disabled()


def toggle(page, name: str) -> None:
    page.locator(f"#ds-main input[name={name}]").evaluate("c => c.click()")


def test_pull_to_refresh_waits_for_a_settings_save(server: Server) -> None:
    with settings_page(server, init=STUB) as (page, errors):
        held: list = []
        page.route(SETTINGS, lambda r: held.append(r))
        assert page.evaluate(MAY) is True
        toggle(page, "private")
        toggle(page, "private")
        poll(page, lambda: len(held) == 1)
        page.evaluate("() => window.scrollTo(0, 0)")
        assert page.evaluate(MAY) is False
        held[0].fulfill(json={"ok": True, "message": "Saved", "was": {}})
        poll(page, lambda: len(held) == 2)
        held[1].fulfill(json={"ok": True, "message": "Saved again", "was": {}})
        page.locator(".toast .msg").filter(has_text="Saved again").wait_for()
        page.evaluate("() => window.scrollTo(0, 0)")
        page.wait_for_function(MAY, timeout=5000)


def test_saves_go_one_at_a_time_in_the_order_they_were_made(server: Server) -> None:
    with settings_page(server) as (page, errors):
        held: list = []
        page.route(SETTINGS, lambda r: held.append(r))
        toggle(page, "private")
        toggle(page, "theorycrafted")
        poll(page, lambda: len(held) >= 1)
        frame(page)
        assert len(held) == 1
        held[0].fulfill(json={"ok": True, "message": "Saved first", "was": {}})
        poll(page, lambda: len(held) == 2)
        held[1].fulfill(json={"ok": True, "message": "Saved second", "was": {}})


def test_a_signed_out_settings_save_is_told_in_the_sites_words_and_undone_on_screen(server: Server) -> None:
    with settings_page(server) as (page, errors):
        page.route(SETTINGS, lambda r: r.fulfill(status=401, json={}))
        box = page.locator("#ds-main input[name=private]")
        was = box.is_checked()
        toggle(page, "private")
        words = page.evaluate("() => window.MtgFetch.SIGNED_OUT")
        expect(page.locator(".cards-toast:not(.session-toast) .msg").filter(has_text=words)).to_have_count(1)
        assert box.is_checked() is was


def test_renaming_a_package_keeps_the_package_mark_under_the_heading(server: Server) -> None:
    with settings_page(server, deck=50) as (page, errors):
        line = page.locator(".ds > .ui-sub")
        assert line.inner_text().replace("\xa0", " ").endswith("” · package")
        name = page.locator("#ds-main [name=name]")
        name.fill("Sultai staples")
        name.press("Tab")
        expect(line).to_contain_text("Sultai staples")
        assert line.inner_text().replace("\xa0", " ") == "“Sultai staples” · package"


def test_enter_on_a_category_name_never_opens_the_page_sending_confirm_step_as_well(server: Server) -> None:
    with settings_page(server) as (page, errors):
        held: list = []
        page.route("**/decks/42/categories**", lambda r: held.append(r))
        rename(page, "Commander", "Leaders")
        poll(page, lambda: len(held) == 1)
        settled(page)
        assert page.locator(".mtgbox:visible").count() == 0
        held[0].continue_()
        expect(page.locator(".mtgbox:visible")).to_have_count(1)


def test_a_submit_with_nothing_ticked_is_stopped_and_the_box_says_why(server: Server) -> None:
    templates(server, "Zz Fresh")
    with settings_page(server) as (page, errors):
        box = open_templates(page)
        sent: list = []
        page.on("request", lambda r: sent.append(r.url) if r.method == "POST" else None)
        page.locator("#tplbox-f").evaluate("f => f.requestSubmit()")
        expect(box.locator(".boxnote")).to_be_visible()
        assert box.locator(".boxnote").inner_text().strip()
        frame(page)
        assert sent == []
