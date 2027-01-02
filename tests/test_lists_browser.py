from __future__ import annotations

import io
from typing import Any

import pytest

from mtg_gateway import profile_page
from mtg_gateway.profile import bio_doc, bio_words

from .test_admin_card_models_browser import HOLD
from .test_card_search_filters_browser import CONTRAST
from .test_cardsearch_browser import _chromium, _page
from .test_editor_browser import _link
from .test_lists_page import _seed
from .test_overflow_sweep_browser import MEASURE
from .test_suggest_browser import Server
from .test_text_zoom_browser import ROOT_200, TEXT_200
from .waits import LIFT_WATCH, expect, form_aged, lifted, open_page, page_ready, poll, quiet, settled

MAIN_BUTTON = ".acts button:is(.primary, .danger, .btn-primary, .btn-danger)"
TEXT = (
    ".lp .ui-table .t, .lp .ui-table .s, .lp .ui-table .sm-only, .lp .list-head, .lp .ui-sub, .lp .btn, "
    ".lp-tabs a, .lp-chip, .ctxmenu [role=menuitem], .mtgbox h2, .mtgbox p, .mtgbox label, "
    ".mtgbox .acts button, .lp-under span"
)
TABS = ["templates", "defaults", "tags", "custom"]
PAGES = [f"/lists/{slug}" for slug in TABS] + ["/collection/wants"]


@pytest.fixture
def server(tmp_path):
    s = Server(tmp_path)
    _seed(s.ark)
    object.__setattr__(s.app.state.gateway.settings, "writes_enabled", True)
    s.start()
    try:
        yield s
    finally:
        s.stop()


def _targets(page, sel: str) -> list[float]:
    settled(page)
    return page.evaluate(
        "(sel) => [...document.querySelectorAll(sel)].filter(b => b.offsetParent !== null)"
        ".map(b => Math.min(b.getBoundingClientRect().width, b.getBoundingClientRect().height))",
        sel,
    )


@pytest.mark.parametrize("width,theme", [(390, "light"), (390, "dark"), (810, "light"), (1366, "dark")])
def test_every_tab_fits_and_its_menu_opens_three_ways(server: Server, width: int, theme: str) -> None:
    from playwright.sync_api import sync_playwright

    sid = _link(server)
    exe = _chromium()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, theme, exe)
        for slug in PAGES:
            open_page(page, f"{server.base}{slug}")
            assert page.evaluate(MEASURE) == [], slug
            assert page.evaluate(CONTRAST, TEXT) == [], slug
            sizes = _targets(page, ".lp .ui-table .kebab, .lp-step button, .lp .list-head .btn, .lp-tabs a")
            if width < 900:
                assert sizes and min(sizes) >= 43.5, (slug, sizes)
            assert page.locator(".lp details.rowmenu[open]").count() == 0
        open_page(page, f"{server.base}/lists/templates")
        row = page.locator(".lp .ui-table .tr[data-row]").filter(has_text="Ramp").first
        row.locator(".kebab").click()
        menu = page.locator(".ctxmenu")
        assert menu.is_visible() and page.locator(".lp details.rowmenu[open]").count() == 0
        items = [t.strip() for t in menu.locator("[role=menuitem]").all_inner_texts()]
        assert items == ["Edit…", "Add to a deck…", "Delete…"]
        last = menu.locator("[role=menuitem]").last
        assert "danger" in (last.get_attribute("class") or "")
        if width < 900:
            assert min(_targets(page, ".ctxmenu [role=menuitem]")) >= 43.5
        assert page.evaluate(MEASURE) == []
        page.keyboard.press("Escape")
        assert menu.count() == 0
        quiet(page)
        row.click(button="right")
        assert page.locator(".ctxmenu").is_visible()
        page.keyboard.press("Escape")
        expect(page.locator(".ctxmenu")).to_have_count(0)
        quiet(page)
        if width < 900:
            page.evaluate(LIFT_WATCH)
            page.evaluate(HOLD, ".lp .ui-table .tr[data-row] .title")
            expect(page.locator(".ctxmenu")).to_be_visible()
            lifted(page)
            assert page.locator(".ctxmenu").is_visible()
            page.keyboard.press("Escape")
            expect(page.locator(".ctxmenu")).to_have_count(0)
            quiet(page)
        row.locator(".kebab").click()
        page.locator(".ctxmenu [role=menuitem]", has_text="Delete…").click()
        box = page.locator("#tpl-del")
        box.wait_for(state="visible")
        assert "Delete the template “Ramp”?" in box.inner_text()
        final = box.locator(MAIN_BUTTON).last
        assert final.inner_text().strip() == "Delete “Ramp”" and "danger" in (
            final.get_attribute("class") or ""
        )
        assert page.evaluate(MEASURE) == []
        assert page.evaluate(CONTRAST, TEXT) == []
        page.keyboard.press("Escape")
        page.locator(".mtgbox-scrim").wait_for(state="detached")
        assert server.ark.account.templates["alice"][0]["name"] == "Ramp"
        browser.close()
    assert errors == []


@pytest.mark.parametrize("zoom", ["root", "text"])
def test_the_page_holds_together_on_a_phone_at_200_percent_text(server: Server, zoom: str) -> None:
    from playwright.sync_api import sync_playwright

    sid = _link(server)
    exe = _chromium()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 390, "light", exe)
        for slug in PAGES:
            open_page(page, f"{server.base}{slug}")
            page.evaluate(ROOT_200 if zoom == "root" else TEXT_200)
            assert page.evaluate(MEASURE) == [], slug
        open_page(page, f"{server.base}/lists/custom")
        page.evaluate(ROOT_200 if zoom == "root" else TEXT_200)
        page.locator("[data-box-open='cc-box']").click()
        page.locator("#cc-box").wait_for(state="visible")
        assert page.evaluate(MEASURE) == []
        browser.close()
    assert errors == []


def test_the_boxes_and_rows_work_in_place(server: Server) -> None:
    from PIL import Image
    from playwright.sync_api import sync_playwright

    ark = server.ark.account
    sid = _link(server)
    exe = _chromium()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1366, "light", exe)
        open_page(page, f"{server.base}/collection/wants")
        row = page.locator(".lp .ui-table .tr[data-row]").first
        assert row.locator(".lp-step.ui-step").count() == 1
        row.locator(".lp-step button[aria-label='One more']").click()
        page.locator(".toast").wait_for(state="visible")
        assert "Saved on Archidekt." in page.locator(".toast").inner_text()
        assert ark.pins["alice"][0]["quantity"] == 2 and row.locator(".lp-step .n").inner_text() == "2"
        note = row.locator("textarea")
        note.fill("Trade for it")
        assert row.locator("[data-counter]").inner_text() == "12\u00a0/\u00a0256"
        with page.expect_response(
            lambda r: r.request.method == "POST" and "action=edit" in (r.request.post_data or "")
        ):
            page.locator("body").click(position={"x": 5, "y": 5})
        assert ark.pins["alice"][0]["notes"] == "Trade for it"
        row.locator(".lp-step button[aria-label='One fewer']").click()
        row.locator(".lp-step button[aria-label='One fewer']").click()
        box = page.locator("#pin-rm")
        box.wait_for(state="visible")
        assert "Remove the pin on “Sol Ring”?" in box.inner_text()
        box.locator(MAIN_BUTTON).last.click()
        page_ready(page, idle=True)
        assert (
            ark.pins["alice"] == [] and "Pin removed on Archidekt." in page.locator(".notice.ok").inner_text()
        )

        open_page(page, f"{server.base}/lists/tags")
        page.locator("[data-box-open='tag-box']").click()
        box = page.locator("#tag-box")
        box.wait_for(state="visible")
        assert box.locator("#tag-h").input_value() == "#fa890d"
        box.locator("#tag-n").fill("Keep")
        box.locator("#tag-h").fill("#1ebb6c")
        assert box.locator("#tag-c").input_value() == "#1ebb6c"
        assert box.locator("#tag-pv .nm").inner_text() == "Keep"
        assert "rgb(30, 187, 108)" in box.locator("#tag-pv").evaluate("e => getComputedStyle(e).borderColor")
        box.locator(MAIN_BUTTON).last.click()
        page_ready(page, idle=True)
        assert [t["name"] for t in ark.tags["alice"]] == ["Cut", "Keep"]
        assert "Color tag created on Archidekt and read back." in page.locator(".notice.ok").inner_text()

        open_page(page, f"{server.base}/lists/defaults")
        page.locator(".lp .ui-table .tr[data-row] .kebab").first.click()
        page.locator(".ctxmenu [role=menuitem]", has_text="Change categories…").click()
        box = page.locator("#def-box")
        box.wait_for(state="visible")
        assert box.locator("input[name=cat][value=Ramp]").is_checked()
        assert box.locator("input[name=main][value=Ramp]").is_checked()
        box.locator("input[name=main][value=Commander]").check()
        assert box.locator("input[name=cat][value=Commander]").is_checked()
        box.locator("input[name=cat][value=Commander]").uncheck()
        assert box.locator("input[name=main][value=Ramp]").is_checked()
        box.locator("input[name=cat][value=Ramp]").uncheck()
        box.locator(MAIN_BUTTON).last.click()
        assert "Tick at least one category" in box.locator(".boxnote").inner_text()
        assert ark.defaults["alice"][9003] == ["Ramp"]
        page.keyboard.press("Escape")
        page.locator(".mtgbox-scrim").wait_for(state="detached")

        open_page(page, f"{server.base}/lists/custom")
        page.locator("[data-box-open='cc-box']").click()
        box = page.locator("#cc-box")
        box.wait_for(state="visible")
        assert box.locator(".bh h2").inner_text() == "New custom card"
        assert box.locator(".lp-pick").first.is_disabled()
        box.locator(MAIN_BUTTON).last.click()
        assert box.locator(".field-err:visible").inner_text() == "Give the card a name."
        box.locator("#f-n").fill("Rift")
        box.locator(MAIN_BUTTON).last.click()
        assert box.locator(".field-err:visible").inner_text() == "Give the card at least one type."
        assert len(ark.customs["alice"]) == 1
        box.locator("label.lp-switch", has_text="Has a back face").click()
        assert box.locator("#cc-back").is_checked()
        assert box.locator("[data-face=b]").get_attribute("aria-selected") == "true"
        page.keyboard.press("Escape")
        page.locator(".mtgbox-scrim").wait_for(state="detached")
        quiet(page)
        page.locator(".lp .ui-table .tr[data-row] .kebab").first.click()
        page.locator(".ctxmenu [role=menuitem]", has_text="Edit…").click()
        box.wait_for(state="visible")
        assert box.locator(".bh h2").inner_text() == "Edit “Grizzled Mentor”"
        assert box.locator("#f-st").input_value() == "Human Advisor"
        raw = io.BytesIO()
        Image.new("RGB", (800, 1000), (200, 40, 40)).save(raw, "JPEG")
        with page.expect_file_chooser() as fc:
            box.locator(".lp-pick").first.click()
        fc.value.set_files({"name": "mentor.jpg", "mimeType": "image/jpeg", "buffer": raw.getvalue()})
        cropper = box.locator(".lp-cropper")
        cropper.wait_for(state="visible")
        assert box.locator(".lp-crop[data-crop=f] img").count() == 1
        assert page.evaluate(MEASURE) == []
        cropper.locator("button", has_text="Use this picture").click()
        page.locator(".toast").wait_for(state="visible")
        assert "Picture saved on Archidekt and read back." in page.locator(".toast").inner_text()
        who, body, _d = ark.uploads[-1]
        assert who == "alice" and body.startswith(b"\x89PNG")
        assert Image.open(io.BytesIO(body)).size == (500, 700)
        assert ark.customs["alice"][0]["frontImageUrl"].startswith("https://")
        assert box.locator(".lp-crop[data-crop=f]").inner_text().strip() == "Picture set"
        page.keyboard.press("Escape")
        page.locator(".mtgbox-scrim").wait_for(state="detached")
        quiet(page)
        page.locator(".lp .ui-table .tr[data-row] .kebab").first.click()
        page.locator(".ctxmenu [role=menuitem]", has_text="Delete…").click()
        box = page.locator("#cc-del")
        box.wait_for(state="visible")
        final = box.locator(".acts button[data-gated]")
        assert final.is_disabled() and "danger" in (final.get_attribute("class") or "")
        box.locator("[data-gate]").check()
        assert final.is_enabled()
        final.click()
        page_ready(page, idle=True)
        assert ark.customs["alice"] == []
        assert "Deleted “Grizzled Mentor” on Archidekt." in page.locator(".notice.ok").inner_text()
        browser.close()
    assert errors == []


def test_an_old_page_keeps_what_was_changed_elsewhere(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    ark = server.ark.account
    sid = _link(server)
    exe = _chromium()
    card, pin = ark.customs["alice"][0], ark.pins["alice"][0]
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1366, "light", exe)

        def edit() -> Any:
            page.locator(".lp .ui-table .tr[data-row] .kebab").first.click()
            page.locator(".ctxmenu [role=menuitem]", has_text="Edit").click()
            box = page.locator("#cc-box")
            box.wait_for(state="visible")
            return box

        open_page(page, f"{server.base}/lists/custom")
        card.update(frontText="written elsewhere")
        box = edit()
        box.locator("#f-t").fill("Token Creature")
        box.locator(MAIN_BUTTON).last.click()
        poll(page, lambda: card["frontTypes"] == "Token Creature")
        page_ready(page, idle=True)
        assert (card["frontText"], card["frontTypes"]) == ("written elsewhere", "Token Creature")

        box = edit()
        box.locator("#f-l").fill("77")
        card.update(frontText="written later")
        open_page(page, f"{server.base}/lists/custom")
        box = edit()
        expect(box.locator("#f-l")).to_have_value("77")
        expect(box.locator("#f-x")).to_have_value("written later")
        page.keyboard.press("Escape")

        open_page(page, f"{server.base}/collection/wants")
        row = page.locator(".lp .ui-table .tr[data-row]").first
        pin.update(quantity=5, notes="theirs")
        more = row.locator(".lp-step button[aria-label='One more']")
        more.click()
        expect(row.locator(".lp-step .n")).to_have_text("5")
        assert pin["quantity"] == 5
        expect(more).to_be_enabled()
        more.click()
        expect(row.locator(".lp-step .n")).to_have_text("6")
        assert (pin["quantity"], pin["notes"]) == (6, "theirs")
        row.locator("textarea").fill("mine")
        row.locator("textarea").press("Enter")
        expect(page.locator(".toast", has_text="the note is now “theirs”")).to_be_visible()
        assert pin["notes"] == "theirs" and row.locator("textarea").input_value() == "mine"
        row.locator("textarea").focus()
        row.locator("textarea").press("Enter")
        poll(page, lambda: pin["notes"] == "mine")
        assert pin["quantity"] == 6
        assert [e for e in errors if "400" not in e] == []
        browser.close()


def test_a_draft_of_one_card_never_lands_in_the_box_of_another(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    ark = server.ark.account
    first = ark.customs["alice"][0]
    first["frontText"] = "text of the first"
    ark.customs["alice"].append({**first, "id": 42, "frontName": "Second", "frontText": "text of the second"})
    sid = _link(server)
    exe = _chromium()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1366, "light", exe)
        box, text = page.locator("#cc-box"), page.locator("#cc-box #f-x")

        def opened(name: str) -> None:
            page.locator(f".lp .ui-table .tr[data-name='{name}'] .kebab").click()
            page.locator(".ctxmenu [role=menuitem]", has_text="Edit").click()
            box.wait_for(state="visible")

        def closed() -> None:
            box.locator(".acts button").first.click()
            page.locator(".mtgbox-scrim").wait_for(state="detached")

        open_page(page, f"{server.base}/lists/custom")
        opened("Second")
        text.fill("a draft of the second")
        closed()
        open_page(page, f"{server.base}/lists/custom")
        for name, want in (
            ("Grizzled Mentor", "text of the first"),
            ("Second", "a draft of the second"),
            ("Second", "a draft of the second"),
            ("Grizzled Mentor", "text of the first"),
        ):
            opened(name)
            expect(box.locator("#f-n")).to_have_value(name)
            expect(text).to_have_value(want)
            expect(box.locator(".draft-note")).to_have_count(1 if name == "Second" else 0)
            closed()
        browser.close()


@pytest.mark.parametrize("then", ["save", "discard"])
def test_a_draft_does_not_replace_a_newer_text_without_asking(server: Server, then: str) -> None:
    from playwright.sync_api import sync_playwright

    card = server.ark.account.customs["alice"][0]
    card.update(frontText="old text", frontPower="2")
    sid = _link(server)
    exe = _chromium()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1366, "light", exe)
        box, text = page.locator("#cc-box"), page.locator("#cc-box #f-x")

        def opened() -> None:
            open_page(page, f"{server.base}/lists/custom")
            page.locator(".lp .ui-table .tr[data-name='Grizzled Mentor'] .kebab").click()
            page.locator(".ctxmenu [role=menuitem]", has_text="Edit").click()
            box.wait_for(state="visible")

        opened()
        text.fill("my typed text")
        card.update(frontText="written elsewhere", frontPower="5")
        opened()
        expect(text).to_have_value("my typed text")
        expect(box.locator("[name=f_p]")).to_have_value("5")
        note = box.locator(".draft-note")
        expect(note).to_contain_text("The saved version was changed in another place")
        save = box.locator(".acts button[type=submit]").last
        if then == "discard":
            note.locator("button", has_text="Discard").click()
            expect(text).to_have_value("written elsewhere")
            text.fill("written here now")
            save.click()
            poll(page, lambda: card["frontText"] == "written here now")
        else:
            save.click()
            expect(box).to_contain_text("is now “written elsewhere”")
            assert (card["frontText"], card["frontPower"]) == ("written elsewhere", "5")
            expect(text).to_have_value("my typed text")
            save.click()
            poll(page, lambda: card["frontText"] == "my typed text")
        assert card["frontPower"] == "5"
        browser.close()


def test_a_profile_draft_does_not_replace_a_newer_bio_without_asking(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    me = server.ark.account.profile("alice")
    sid = _link(server)
    exe = _chromium()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1366, "light", exe)
        where = f"{server.base}/account/details/profile"
        bio = page.locator("textarea[name=bio]")
        save = page.locator(
            "form:has(textarea[name=bio]) button.primary, form:has([name=bio]) .primary"
        ).first
        open_page(page, where)
        bio.fill("my typed bio")
        me["profile"]["bio"] = bio_doc("written elsewhere")
        profile_page._PROFILE.clear()
        open_page(page, where)
        expect(bio).to_have_value("my typed bio")
        expect(page.locator(".draft-note")).to_contain_text("The saved version was changed in another place")
        form_aged(page)
        save.click()
        expect(page.locator("main")).to_contain_text("is now “written elsewhere”")
        assert bio_words(me["profile"]["bio"]) == "written elsewhere"
        expect(bio).to_have_value("my typed bio")
        form_aged(page)
        save.click()
        poll(page, lambda: bio_words(me["profile"]["bio"]) == "my typed bio")
        browser.close()


def test_a_note_with_two_spaces_can_be_changed_again(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    pin = server.ark.account.pins["alice"][0]
    sid = _link(server)
    exe = _chromium()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1366, "light", exe)
        open_page(page, f"{server.base}/collection/wants")
        note = page.locator(".lp .ui-table .tr[data-row] textarea").first
        for typed, stored in (("two  spaces", "two spaces"), ("two  spaces now", "two spaces now")):
            note.fill(typed)
            note.press("Enter")
            poll(page, lambda stored=stored: pin["notes"] == stored)
            expect(note).not_to_have_attribute("aria-busy", "true")
        assert errors == []
        browser.close()
