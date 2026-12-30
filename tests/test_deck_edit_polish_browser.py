from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

from .deck_add import add_card
from .test_deck_being_made_browser import _making
from .test_deck_menu_browser import Server, _chromium, _file_under, _page
from .waits import open_page, quiet, reload_page

pytest.importorskip("playwright")


@pytest.fixture
def server(tmp_path: Path):
    s = Server(tmp_path)
    s.start()
    try:
        yield s
    finally:
        s.stop()


def _items(page) -> list[str]:
    menu = page.locator(".ctxmenu[role=menu]")
    menu.wait_for(timeout=3000)
    return [" ".join(t.split()) for t in menu.locator("[role=menuitem]").all_inner_texts()]


@pytest.mark.parametrize("width", [390, 1280])
def test_the_deck_menu_offers_no_edits_while_the_deck_is_made(server: Server, width: int) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    _making(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width)
        open_page(page, f"{server.base}/decks/42?view=text")
        page.locator(".banner button.deckmenu").click()
        items = _items(page)
        assert "Deck stats" in items and "Share…" in items and "Export…" in items
        for edit in ("Rename…", "Move to folder…", "Deck settings", "Delete deck…"):
            assert edit not in items, items
        page.keyboard.press("Escape")
        server.app.state.gateway.decks._being_made.pop("42", None)
        page.locator("#quick:not([disabled])").wait_for(timeout=15_000)
        page.locator(".banner button.deckmenu").click()
        items = _items(page)
        assert "Rename…" in items and "Delete deck…" in items and "Deck settings" in items
        assert errors == []
        browser.close()


def test_the_card_menu_names_the_category_a_side_row_leaves(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    _file_under(server, "Rampant Growth", ["Sideboard"])
    side = {"name": "Sideboard", "includedInDeck": False, "isPremier": False}
    server.ark.decks[42]["categories"].append(side)
    _chromium()
    sid = server.sign_in_and_link()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1280)
        open_page(page, f"{server.base}/decks/42?view=text")
        side = page.locator(".deckview .row.side[data-card='Rampant Growth']").first
        side.click(button="right")
        items = _items(page)
        assert "Remove from “Sideboard”" in items and "Remove from deck" not in items, items
        page.keyboard.press("Escape")
        main = page.locator(".deckview .row:not(.side)[data-card='Cultivate']").first
        main.click(button="right")
        assert "Remove from deck" in _items(page)
        assert errors == []
        browser.close()


@pytest.mark.parametrize("width", [390, 1280])
def test_a_folder_tiles_menu_button_never_sits_on_its_name(server: Server, width: int) -> None:
    from playwright.sync_api import sync_playwright

    long_name = "Commander decks in progress and testing builds for Friday Night Magic"
    server.ark.folders["alice"] = [{"id": 501, "name": long_name, "private": False}]
    _chromium()
    sid = server.sign_in_and_link()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width)
        open_page(page, f"{server.base}/decks")
        tile = page.locator("ul.folderlist li.folder").first
        name = tile.locator(".name").bounding_box()
        kebab = tile.locator("button.kebab").bounding_box()
        assert name["x"] + name["width"] <= kebab["x"], (name, kebab)
        assert errors == []
        browser.close()


def test_the_packages_tab_shows_one_empty_state_under_its_heading(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    server.ark.folders["alice"] = [{"id": 501, "name": "Packages here", "private": False}]
    _chromium()
    sid = server.sign_in_and_link()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 390)
        open_page(page, f"{server.base}/decks?show=packages")
        empty = page.locator("#pk-empty")
        empty.wait_for(timeout=5000)
        assert page.locator("p.empty:visible").count() == 1
        assert page.locator("a.btn-primary", has_text="New package").count() == 1
        assert page.locator("a.btn-primary", has_text="New deck").count() == 0
        head = page.locator("#fv-decks").bounding_box()
        folders = page.locator("#fv-folders").bounding_box()
        at = empty.bounding_box()
        assert folders["y"] < head["y"] < at["y"], (folders, head, at)
        open_page(page, f"{server.base}/decks?show=packages&folder=501")
        page.locator("#pk-empty").wait_for(timeout=5000)
        shown = page.locator("p.empty:visible")
        assert shown.count() == 1 and "No packages here yet" in shown.inner_text()
        assert errors == []
        browser.close()


from mtg_gateway import decks as decks_mod  # noqa: E402

from .test_deck_views_browser import _error, _held, _menu_page, _open_menu  # noqa: E402


def test_a_save_archidekt_took_unanswered_is_saved(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    server.ark.timeout_card_writes = True
    _chromium()
    with sync_playwright() as p:
        browser, page, errors = _menu_page(p, server, 390, 844, "dark")
        row = page.locator(".deckview .row[data-card='Cultivate']").first
        n = server.quantity("Cultivate")
        menu = _open_menu(page, row)
        menu.locator(".qtyrow .step").nth(1).click()
        note = page.locator(".deck-toast .msg", has_text="Saved.")
        note.wait_for(timeout=15_000)
        assert note.inner_text().startswith("Saved."), note.inner_text()
        assert page.locator(".deck-toast.error").count() == 0
        assert row.get_attribute("data-qty") == str(n + 1)
        assert server.quantity("Cultivate") == n + 1
        assert errors == []
        browser.close()


def test_a_timed_out_save_the_deck_does_not_show_is_not_saved(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    server.ark.timeout_card_writes = True
    server.ark.fail_patch_silently = True
    _chromium()
    with sync_playwright() as p:
        browser, page, errors = _menu_page(p, server, 390, 844, "dark")
        row = page.locator(".deckview .row[data-card='Cultivate']").first
        n = server.quantity("Cultivate")
        menu = _open_menu(page, row)
        menu.locator(".qtyrow .step").nth(1).click()
        note = page.locator(".deck-toast.error .msg")
        note.wait_for(timeout=15_000)
        assert "not saved: Archidekt didn't answer in time." in note.inner_text(), note.inner_text()
        assert page.locator(".deck-toast.error button", has_text="Try again").count() == 1
        assert row.get_attribute("data-qty") == str(n)
        assert menu.locator(".qtyrow .n").inner_text() == str(n)
        assert server.quantity("Cultivate") == n
        assert errors == []
        browser.close()


def test_try_again_sends_a_refused_change_once_more(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    with sync_playwright() as p:
        browser, page, errors = _menu_page(p, server, 1280, 800, "light")
        row = page.locator(".deckview .row[data-card='Cultivate']").first
        n = server.quantity("Cultivate")
        copies = f"{n}\u00a0{'copy' if n == 1 else 'copies'}"
        was = f"Cultivate is back to {copies}."
        server.ark.fail_card_writes = True
        menu = _open_menu(page, row)
        menu.locator(".qtyrow .step").nth(1).click()
        text = _error(page)
        assert text.startswith("Quantity not saved:") and text.endswith(was), text
        assert "503" not in text and "HTTP" not in text
        again = page.locator(".deck-toast.error button", has_text="Try again")
        assert again.count() == 1 and row.get_attribute("data-qty") == str(n)
        server.ark.fail_card_writes = False
        again.click()
        page.locator(".deck-toast .msg", has_text="Saved").wait_for(timeout=8000)
        assert page.locator(".deck-toast button", has_text="Undo").count() == 1
        assert row.get_attribute("data-qty") == str(n + 1) and server.quantity("Cultivate") == n + 1
        server.ark.fail_card_writes = True
        page.keyboard.press("Escape")
        menu = _open_menu(page, row)
        menu.locator(".qtyrow .step").nth(1).click()
        assert _error(page).endswith(f"Cultivate is back to {n + 1}\u00a0copies.")
        page.locator(".deck-toast.error button", has_text="Try again").click()
        text = _error(page)
        assert text.startswith("Change to Cultivate not saved:") and "is back" not in text, text
        assert page.locator(".deck-toast.error button", has_text="Try again").count() == 1
        assert row.get_attribute("data-qty") == str(n + 1) and server.quantity("Cultivate") == n + 1
        assert errors == []
        browser.close()


def test_a_slow_save_ends_on_the_deck_page_with_undo(server: Server, monkeypatch) -> None:
    from playwright.sync_api import sync_playwright

    monkeypatch.setattr(decks_mod, "APPLY_WAIT_SECONDS", 0.5)
    _chromium()
    with sync_playwright() as p:
        browser, page, errors = _menu_page(p, server, 390, 844, "dark")
        row = page.locator(".deckview .row[data-card='Cultivate']").first
        n = server.quantity("Cultivate")
        held = _held(server)
        try:
            menu = _open_menu(page, row)
            menu.locator(".qtyrow .step").nth(1).click()
            saying = page.locator(".deck-toast .msg", has_text=f"Saving Cultivate: {n + 1} copies…")
            saying.wait_for(timeout=5000)
            page.wait_for_timeout(2500)
            assert page.locator(".deck-toast a", has_text="Review page").count() == 0
            assert "Saving Cultivate" in page.locator(".deck-toast .msg").inner_text()
            assert row.get_attribute("data-qty") == str(n + 1)
        finally:
            held.set()
        page.locator(".deck-toast .msg", has_text="Saved").wait_for(timeout=10_000)
        assert row.get_attribute("data-qty") == str(n + 1) and server.quantity("Cultivate") == n + 1
        page.locator(".deck-toast button", has_text="Undo").click()
        page.locator(".deck-toast .msg", has_text="Undone").wait_for(timeout=10_000)
        assert row.get_attribute("data-qty") == str(n) and server.quantity("Cultivate") == n
        assert errors == []
        browser.close()


def test_a_reload_during_a_slow_save_shows_the_strip_then_the_result(server: Server, monkeypatch) -> None:
    from playwright.sync_api import sync_playwright

    monkeypatch.setattr(decks_mod, "APPLY_WAIT_SECONDS", 0.5)
    _chromium()
    with sync_playwright() as p:
        browser, page, errors = _menu_page(p, server, 390, 844, "dark")
        row = page.locator(".deckview .row[data-card='Cultivate']").first
        n = server.quantity("Cultivate")
        held = _held(server)
        try:
            menu = _open_menu(page, row)
            with page.expect_response(lambda r: r.url.endswith("/api/v1/decks/42/edit")):
                menu.locator(".qtyrow .step").nth(1).click()
            page.locator(".deck-toast .msg", has_text="Saving Cultivate").wait_for(timeout=5000)
            reload_page(page)
            strip = page.locator("p.notice.saving[data-busy]")
            assert strip.is_visible() and "Saving 1 change…" in strip.inner_text()
            assert strip.get_attribute("role") == "status"
            fresh = page.locator(".deckview .row[data-card='Cultivate']").first
            assert fresh.get_attribute("data-qty") == str(n)
        finally:
            held.set()
        page.wait_for_function(
            "() => !document.querySelector('p.notice.saving') && "
            f"document.querySelector(\".deckview .row[data-card='Cultivate']\").dataset.qty === '{n + 1}'",
            timeout=15_000,
        )
        assert server.quantity("Cultivate") == n + 1
        assert errors == []
        browser.close()


from .test_deck_categories import _give_categories  # noqa: E402

_WAS = "() => document.querySelector('input[name=was_%s]').value === '%s'"


@pytest.mark.parametrize(("width", "scheme"), [(390, "dark"), (1280, "light")])
def test_deck_settings_save_each_change_at_once_with_undo(server: Server, width: int, scheme: str) -> None:
    from playwright.sync_api import sync_playwright

    _give_categories(server.ark)
    _chromium()
    sid = server.sign_in_and_link()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, color_scheme=scheme)
        open_page(page, f"{server.base}/decks/42/settings")
        assert page.locator("#ds-main button:visible", has_text="Save changes").count() == 0
        assert page.locator("#catform button:visible", has_text="Save categories").count() == 0
        assert page.locator("#catform button:visible", has_text="Undo changes").count() == 0
        assert "as you make it" in page.locator("#ds-main .foot").inner_text()
        private = page.locator("#private")
        private.check(force=True)
        toast = page.locator(".toast .msg", has_text="Saved to Archidekt")
        toast.wait_for(timeout=8000)
        assert server.ark.decks[42]["private"] is True
        assert page.locator("input[name=was_private]").get_attribute("value") == "1"
        page.locator(".toast button", has_text="Undo").click()
        page.wait_for_function(_WAS % ("private", ""), timeout=8000)
        assert server.ark.decks[42]["private"] is False and not private.is_checked()
        name = page.locator("#name")
        name.fill("Renamed on the page")
        name.press("Tab")
        page.wait_for_function(_WAS % ("name", "Renamed on the page"), timeout=8000)
        assert server.ark.decks[42]["name"] == "Renamed on the page"
        server.ark.fail_deck_update = True
        name.fill("Refused name")
        name.press("Tab")
        page.locator(".toast.error").wait_for(timeout=8000)
        assert name.input_value() == "Refused name" and name.get_attribute("aria-invalid") == "true"
        assert page.locator("input[name=was_name]").get_attribute("value") == "Renamed on the page"
        assert server.ark.decks[42]["name"] == "Renamed on the page"
        server.ark.fail_deck_update = False
        page.locator(".toast .close").click()
        ramp = page.locator("#catform li[data-name='Ramp']")
        cid = ramp.get_attribute("data-cat")
        ramp.locator(f"input[name='not_in_price_{cid}']").check(force=True)
        page.locator(".toast .msg", has_text="Categories saved").wait_for(timeout=8000)
        ramp = page.locator("#catform li[data-name='Ramp']")
        assert ramp.locator(f"input[name='not_in_price_{cid}']").is_checked()
        assert ramp.locator(f"input[name='was_not_in_price_{cid}']").get_attribute("value") == "1"
        updates = len(server.ark.updates)
        ramp.locator(f"input[name='premier_{cid}']").check(force=True)
        box = page.locator(".mtgbox[role=dialog]:not([hidden])")
        box.wait_for(timeout=5000)
        assert "Change the commander category?" in box.locator("h2").inner_text()
        box.locator("button", has_text="Cancel").click()
        quiet(page)
        assert not ramp.locator(f"input[name='premier_{cid}']").is_checked()
        assert len(server.ark.updates) == updates
        assert errors == []
        browser.close()


_LABELS = (
    "() => [document.querySelector('.ds a.ui-back').textContent,"
    " document.querySelector('.ds > .ui-sub').textContent]"
)


@pytest.mark.parametrize("width", [390, 1280])
def test_a_rename_on_deck_settings_renames_the_pages_own_labels(server: Server, width: int) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    old = server.ark.decks[42]["name"]
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width)
        open_page(page, f"{server.base}/decks/42/settings")
        assert page.evaluate(_LABELS) == ["Deck", f"“{old}”"]
        name = page.locator("#name")
        name.fill("Renamed on the page")
        name.press("Tab")
        page.locator(".toast .msg", has_text="Saved to Archidekt").wait_for(timeout=8000)
        assert server.ark.decks[42]["name"] == "Renamed on the page"
        assert page.evaluate(_LABELS) == ["Deck", "“Renamed on the page”"]
        page.locator(".toast button", has_text="Undo").click()
        page.wait_for_function(_WAS % ("name", old), timeout=8000)
        assert page.evaluate(_LABELS) == ["Deck", f"“{old}”"]
        reload_page(page)
        assert page.evaluate(_LABELS) == ["Deck", f"“{old}”"]
        assert errors == []
        browser.close()


def test_leaving_deck_settings_while_a_save_runs_asks_first(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1280)
        open_page(page, f"{server.base}/decks/42/settings")
        asks = (
            "() => { const e = new Event('beforeunload', {cancelable: true}); window.dispatchEvent(e);"
            " return e.defaultPrevented; }"
        )
        assert page.evaluate(asks) is False
        held = []
        page.route("**/decks/42/settings", lambda route: held.append(route))
        page.locator("#private").check(force=True)
        page.wait_for_function("() => true")
        for _ in range(40):
            if held:
                break
            page.wait_for_timeout(50)
        assert held, "the save never left the page"
        assert page.evaluate(asks) is True
        held[0].continue_()
        page.locator(".toast .msg", has_text="Saved to Archidekt").wait_for(timeout=8000)
        assert page.evaluate(asks) is False
        assert errors == []
        browser.close()


@pytest.mark.parametrize("width", [390, 1280])
def test_the_commander_bracket_turns_on_with_the_commander_format(server: Server, width: int) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    server.ark.decks[42].pop("deckFormat", None)
    sid = server.sign_in_and_link()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width)
        open_page(page, f"{server.base}/decks/42/settings")
        bracket = page.locator("#edh_bracket")
        shown = page.locator("#ds-main .ui-row:has(#edh_bracket) button.msel-btn")
        assert bracket.is_disabled()
        assert shown.first.is_disabled()
        page.locator("#deck_format").select_option("commander", force=True)
        page.locator(".toast .msg", has_text="Saved to Archidekt").wait_for(timeout=8000)
        assert server.ark.decks[42]["deckFormat"] == 3
        assert bracket.is_enabled() and shown.first.is_enabled()
        page.locator(".toast .close").click()
        bracket.select_option("1", force=True)
        page.wait_for_function(_WAS % ("edh_bracket", "1"), timeout=8000)
        assert server.ark.decks[42]["edhBracket"] == 1
        assert page.locator(".toast.error").count() == 0
        page.locator(".toast .close").click()
        page.locator("#deck_format").select_option("standard", force=True)
        page.wait_for_function(_WAS % ("edh_bracket", ""), timeout=8000)
        assert server.ark.decks[42]["edhBracket"] is None
        assert bracket.is_disabled() and bracket.input_value() == ""
        page.locator(".toast button", has_text="Undo").click()
        page.wait_for_function(_WAS % ("deck_format", "commander"), timeout=8000)
        assert bracket.is_enabled()
        assert errors == []
        browser.close()


SHOTS = Path(os.environ.get("MTG_SHOTS") or tempfile.gettempdir()) / "wp-deck-shots"
SHOTS.mkdir(parents=True, exist_ok=True)


@pytest.mark.parametrize(("width", "height", "scheme"), [(390, 844, "dark"), (1280, 800, "light")])
def test_add_a_card_puts_the_copy_in_place_with_undo(
    server: Server, width: int, height: int, scheme: str
) -> None:
    from playwright.sync_api import sync_playwright

    server.app.state.gateway.scan.names.set_names(["Swamp", "Cultivate"])
    _chromium()
    with sync_playwright() as p:
        browser, page, errors = _menu_page(p, server, width, height, scheme)
        url = page.url
        assert page.locator(".deckview .row[data-card='Swamp']").count() == 0
        box = page.locator("#quick")
        add_card(page, "Swamp")
        page.locator(".deck-toast .msg", has_text="Added Swamp").wait_for(timeout=8000)
        assert page.url == url
        row = page.locator(".deckview .row[data-card='Swamp']")
        assert row.count() == 1 and row.get_attribute("data-qty") == "1"
        assert row.locator("xpath=ancestor::section[@class='stack']").count() == 1
        before = row.locator("xpath=preceding-sibling::li[contains(@class,'row')]").evaluate_all(
            "rs => rs.map(r => r.getAttribute('data-card'))"
        )
        assert all(n < "Swamp" for n in before), before
        assert server.quantity("Swamp") == 1
        assert box.input_value() == ""
        page.screenshot(path=str(SHOTS / f"quick-add-{width}-{scheme}.png"))
        page.locator(".deck-toast button", has_text="Undo").click()
        page.locator(".deck-toast .msg", has_text="Undone").wait_for(timeout=8000)
        assert page.locator(".deckview .row[data-card='Swamp']").count() == 0
        assert server.quantity("Swamp") == 0
        n = server.quantity("Cultivate")
        box.fill("Cultivate")
        box.press("Enter")
        page.locator(".mtgbox.addbox-preview .aphave", has_text="Already here").wait_for(timeout=8000)
        page.locator(".mtgbox.addbox-preview button", has_text="Add to deck").click()
        page.locator(".deck-toast .msg", has_text="Added Cultivate").wait_for(timeout=8000)
        cult = page.locator(".deckview .row[data-card='Cultivate']").first
        assert cult.get_attribute("data-qty") == str(n + 1)
        assert server.quantity("Cultivate") == n + 1
        updates = len(server.ark.updates)
        box.fill("Zzyzx")
        box.press("Enter")
        text = _error(page)
        assert "No card is named" in text and "Zzyzx" in text, text
        assert page.locator(".deck-toast.error button", has_text="Try again").count() == 0
        assert page.locator(".deck-toast.error a.btn", has_text="Search cards").count() == 1
        assert page.url == url and box.input_value() == "Zzyzx"
        assert len(server.ark.updates) == updates
        assert errors == []
        browser.close()


_BANNER_FACTS = "() => document.querySelector('.banner .rows').innerText.replace(/\\s+/g, ' ').trim()"


@pytest.mark.parametrize(("width", "height", "scheme"), [(390, 844, "dark"), (1280, 800, "light")])
def test_an_edit_in_place_leaves_the_banner_as_a_reload_draws_it(
    server: Server, width: int, height: int, scheme: str
) -> None:
    from playwright.sync_api import sync_playwright

    server.app.state.gateway.scan.names.set_names(["Swamp"])
    _chromium()
    with sync_playwright() as p:
        browser, page, errors = _menu_page(p, server, width, height, scheme)
        before = page.evaluate(_BANNER_FACTS)
        add_card(page, "Swamp")
        page.locator(".deck-toast .msg", has_text="Added Swamp").wait_for(timeout=8000)
        added = page.evaluate(_BANNER_FACTS)
        assert added != before, added
        reload_page(page)
        assert page.evaluate(_BANNER_FACTS) == added
        add_card(page, "Swamp")
        page.locator(".deck-toast .msg", has_text="Added Swamp").wait_for(timeout=8000)
        page.locator(".deck-toast button", has_text="Undo").click()
        page.locator(".deck-toast .msg", has_text="Undone").wait_for(timeout=8000)
        undone = page.evaluate(_BANNER_FACTS)
        reload_page(page)
        assert page.evaluate(_BANNER_FACTS) == undone
        assert errors == []
        browser.close()


@pytest.mark.parametrize(("width", "height", "scheme"), [(390, 844, "dark"), (1280, 800, "light")])
def test_add_a_card_with_no_name_says_so_at_the_field_and_keeps_focus_there(
    server: Server, width: int, height: int, scheme: str
) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    with sync_playwright() as p:
        browser, page, errors = _menu_page(p, server, width, height, scheme)
        sent = []
        page.on("request", lambda r: sent.append(r.url) if r.method == "POST" else None)
        box = page.locator("#quick")
        for press in ("enter", "spaces"):
            box.focus()
            if press == "spaces":
                box.fill("   ")
            box.press("Enter")
            focused = page.evaluate("() => document.activeElement && document.activeElement.id")
            assert focused == "quick", press
            assert box.evaluate("e => e.validationMessage") == "Type a card name.", press
            assert box.get_attribute("aria-invalid") == "true", press
            assert page.locator(".mtgbox.addbox-preview").count() == 0
            box.fill("")
        box.type("C")
        assert box.evaluate("e => e.validationMessage") == ""
        assert box.get_attribute("aria-invalid") is None
        assert sent == [] and server.ark.updates == []
        assert errors == []
        browser.close()
