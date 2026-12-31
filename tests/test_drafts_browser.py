from __future__ import annotations

from pathlib import Path

import pytest

from .test_deck_menu_browser import Server, _chromium, _page
from .waits import open_page, reload_page

pytest.importorskip("playwright")

LIST = "1 Sol Ring\n1 Arcane Signet\n1 Cultivate"


@pytest.fixture
def server(tmp_path: Path):
    s = Server(tmp_path)
    s.start()
    try:
        yield s
    finally:
        s.stop()


def _open_paste(page) -> None:
    box = page.locator("#newdeck")
    box.wait_for()
    box.locator(".nd-tabs [data-src=paste]").click()


@pytest.mark.parametrize("width", [412, 1280])
def test_new_deck_box_keeps_its_draft_through_a_reload_and_an_ended_sign_in(
    server: Server, width: int
) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width)
        try:
            open_page(page, f"{server.base}/decks/new")
            _open_paste(page)
            page.locator("#newdeck #name").fill("Kept draft")
            page.locator("#newdeck #source").fill(LIST)
            page.locator("#newdeck input[name=private]").check()
            reload_page(page)
            box = page.locator("#newdeck")
            box.wait_for()
            assert box.locator("#name").input_value() == "Kept draft"
            assert box.locator("#source").input_value() == LIST
            assert box.locator("input[name=private]").is_checked()
            assert box.locator(".nd-tabs [data-src=paste]").get_attribute("aria-selected") == "true"
            assert "3 cards" in box.locator(".nd-pn").inner_text()

            page.route(
                "**/login?*", lambda r: r.fulfill(status=200, content_type="text/html", body="<p>sign in</p>")
            )
            page.context.clear_cookies()
            box.locator(".acts button.primary", has_text="Create deck").click()
            page.wait_for_url("**/login?next=/decks/new?draft=1", timeout=8000)
            page.context.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
            open_page(page, f"{server.base}/decks/new?draft=1")
            box = page.locator("#newdeck")
            box.wait_for()
            assert box.locator("#name").input_value() == "Kept draft"
            assert box.locator("#source").input_value() == LIST

            box.locator(".acts button.primary", has_text="Create deck").click()
            page.wait_for_url("**/decks/*?ok=created", timeout=15000)
            open_page(page, f"{server.base}/decks/new")
            box = page.locator("#newdeck")
            box.wait_for()
            assert box.locator("#name").input_value() == ""
            assert box.locator("#source").input_value() == ""
            assert errors == [], errors
        finally:
            browser.close()


def test_binder_import_and_deck_comment_keep_their_drafts(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1280)
        try:
            open_page(page, f"{server.base}/collection?add=import")
            area = page.locator("#importtext")
            area.wait_for()
            area.fill("4 Lightning Bolt\n2 Counterspell")
            reload_page(page)
            open_page(page, f"{server.base}/collection?add=import")
            assert page.locator("#importtext").input_value() == "4 Lightning Bolt\n2 Counterspell"

            open_page(page, f"{server.base}/decks/42")
            ctext = page.locator("#ctext")
            ctext.scroll_into_view_if_needed()
            ctext.fill("A long comment typed on a phone")
            reload_page(page)
            assert page.locator("#ctext").input_value() == "A long comment typed on a phone"
            page.evaluate(
                "() => document.querySelector('header.topbar [data-who]').setAttribute('data-who', 'other')"
            )
            keys = page.evaluate("() => Object.keys(localStorage).filter(k => k.startsWith('mtg_draft:'))")
            assert keys and all(":other:" not in k for k in keys), keys
            assert errors == [], errors
        finally:
            browser.close()


@pytest.mark.parametrize("width", [412, 1280])
def test_a_draft_put_back_says_so_and_discard_clears_it_while_esc_keeps_it(
    server: Server, width: int
) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width)
        try:
            open_page(page, f"{server.base}/decks/new")
            box = page.locator("#newdeck")
            box.wait_for()
            assert box.locator(".draft-note").count() == 0
            box.locator("#name").fill("Old idea")
            page.keyboard.press("Escape")
            page.wait_for_function("() => document.getElementById('newdeck').hidden")
            open_page(page, f"{server.base}/decks/new")
            box = page.locator("#newdeck")
            box.wait_for()
            assert box.locator("#name").input_value() == "Old idea"
            note = box.locator(".draft-note")
            assert note.is_visible() and note.inner_text().startswith("Your unsent draft is back.")
            assert note.get_attribute("role") == "status"
            discard = note.locator("button", has_text="Discard")
            bb = discard.bounding_box()
            assert bb and bb["height"] >= 44, bb
            box.locator(".acts button", has_text="Cancel").click()
            page.wait_for_function("() => document.getElementById('newdeck').hidden")
            open_page(page, f"{server.base}/decks/new")
            box = page.locator("#newdeck")
            box.wait_for()
            assert box.locator("#name").input_value() == "Old idea"
            box.locator(".draft-note button", has_text="Discard").click()
            assert box.locator("#name").input_value() == ""
            assert box.locator(".draft-note").count() == 0
            assert box.locator(".nd-pt").inner_text() == "Unnamed deck"
            open_page(page, f"{server.base}/decks/new")
            box = page.locator("#newdeck")
            box.wait_for()
            assert box.locator("#name").input_value() == "" and box.locator(".draft-note").count() == 0

            open_page(page, f"{server.base}/decks/42")
            ctext = page.locator("#ctext")
            ctext.scroll_into_view_if_needed()
            ctext.fill("A comment typed on a phone")
            reload_page(page)
            form = page.locator("form.newcomment")
            assert form.locator("#ctext").input_value() == "A comment typed on a phone"
            note = form.locator(".draft-note")
            assert note.is_visible() and note.inner_text().startswith("Your unsent draft is back.")
            form.locator("#ctext").press("End")
            form.locator("#ctext").type(" and more")
            assert form.locator(".draft-note").count() == 0
            reload_page(page)
            form = page.locator("form.newcomment")
            assert form.locator("#ctext").input_value() == "A comment typed on a phone and more"
            form.locator(".draft-note button", has_text="Discard").click()
            assert form.locator("#ctext").input_value() == ""
            assert errors == [], errors
        finally:
            browser.close()


FIELDS: list[tuple[str, str, dict[str, str]]] = [
    ("/decks/42/settings", "", {"#name": "Kept name", "#description": "Kept description"}),
    ("/decks/42/compare", "", {"#cmp-with": "9999"}),
    ("/decks/42/compare", "fold:.cmp-form summary", {".cmp-form textarea[name=paste]": "1 Sol Ring"}),
    ("/decks/42/help", "", {"#dx-hg": "Win by turn six every game", "#dx-hi": "Too slow to start"}),
    ("/decks/42/report-to-archidekt", "", {"#dx-rm": "Stolen art on the cover"}),
    ("/decks/42/contest", "", {"#dx-es": "Simic ramp, big sea monsters"}),
    (
        "/forum/thread/700007",
        "click:#fm-contest .btn:has-text('Enter a deck…')",
        {"#fm-es": "Big sea monsters"},
    ),
    ("/forum/thread/700002", "report", {"#dx-rcm": "Spam in the first post"}),
    ("/reports", "fold:.rp-paste summary", {".rp-paste-f textarea": "1 Sol Ring\n1 Arcane Signet"}),
    ("/collection/wants", "", {".lp-note textarea": "Trade for it"}),
]


def _open(page, how: str) -> None:
    if not how:
        return
    kind, _, sel = how.partition(":")
    if kind == "fold":
        if not page.locator(sel).evaluate("(e) => e.parentElement.open"):
            page.locator(sel).click()
    elif kind == "click":
        page.locator(sel).click()
    elif kind == "report":
        page.locator(".fm-post .kebab").first.click()
        page.locator(".ctxmenu [role=menuitem]", has_text="Report post…").click()
        page.locator("#reportcomment").wait_for(state="visible")
    else:
        raise AssertionError(how)


def _post_reject(page, base: str, csrf: str) -> None:
    page.evaluate(
        """([base, csrf]) => {
          const f = document.createElement("form");
          f.method = "post"; f.action = base + "/proposals/select";
          const fields = [["csrf", csrf], ["pick", "abc"], ["action", "reject"], ["back", "/proposals"]];
          for (const [k, v] of fields) {
            const i = document.createElement("input");
            i.type = "hidden"; i.name = k; i.value = v;
            f.appendChild(i);
          }
          document.body.appendChild(f); f.submit();
        }""",
        [base, csrf],
    )
    page.wait_for_selector("form.rejectconfirm")
    page.wait_for_function("() => document.querySelector('form.rejectconfirm').__draft")


def test_every_free_text_field_keeps_what_was_typed_through_a_reload(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    from .test_forum_page import _contest, _reply

    ark = server.ark
    _contest(ark)
    _reply(ark, 700002, "amy", "Arcane Signet, every time.")
    acct = ark.account
    acct.pins["alice"] = [
        {"id": 31, "card": acct._card(9003), "notes": "", "modifier": "Normal", "quantity": 1}
    ]
    _chromium()
    sid = server.sign_in_and_link()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1280)
        try:
            for path, how, fields in FIELDS:
                open_page(page, f"{server.base}{path}")
                _open(page, how)
                for sel, text in fields.items():
                    f = page.locator(sel).first
                    f.wait_for(state="visible")
                    f.click()
                    page.keyboard.press("Control+a")
                    f.press_sequentially(text)
                reload_page(page)
                _open(page, how)
                for sel, text in fields.items():
                    assert page.locator(sel).first.input_value() == text, (path, sel)
                assert page.locator(".draft-note:visible").count() >= 1, path
                page.evaluate("() => localStorage.clear()")
            open_page(page, f"{server.base}/proposals")
            csrf = page.locator("input[name=csrf]").first.input_value()
            _post_reject(page, server.base, csrf)
            page.locator("#reject-reason").press_sequentially("Not this week")
            _post_reject(page, server.base, csrf)
            assert page.locator("#reject-reason").input_value() == "Not this week"
            assert errors == [], errors
        finally:
            browser.close()


def test_a_refused_list_comes_back_after_more_was_typed_in_the_name(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    refused = LIST + "\n0 Island"
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1280)
        open_page(page, f"{server.base}/decks/new")
        _open_paste(page)
        page.locator("#newdeck #name").fill("My list")
        page.locator("#newdeck #source").fill(refused)
        page.locator("#newdeck .acts button.primary", has_text="Create deck").click()
        page.get_by_text("0 Island").first.wait_for()
        assert page.locator("#newdeck #source").input_value() == refused
        page.locator("#newdeck #name").press_sequentially(" two")
        open_page(page, f"{server.base}/decks")
        open_page(page, f"{server.base}/decks/new")
        assert page.locator("#newdeck #source").input_value() == refused
        assert "two" in page.locator("#newdeck #name").input_value()
        browser.close()
