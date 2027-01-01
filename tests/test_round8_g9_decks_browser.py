from __future__ import annotations

import pytest

from .test_cardsearch_browser import _chromium, _page
from .test_editor_browser import _link
from .test_folder_view_browser import server  # noqa: F401
from .test_suggest_browser import Server
from .waits import open_page

pytest.importorskip("playwright")

SELECTED = ".ui-bar[aria-label='Selected decks']"
TICKED = (
    "() => [...document.querySelectorAll('#decks-list input[name=deck_id]:checked')]"
    ".map(b => b.value).sort().join()"
)
HIDDEN = "() => !!document.querySelector(\"#decks-list li[data-deck-id='62'].sh-off\")"


@pytest.fixture
def packaged(server: Server) -> Server:  # noqa: F811
    server.ark.decks[62]["cardPackage"] = {
        "id": 900,
        "keywords": "ramp",
        "budget": None,
        "intendedFormats": [3],
        "importCount": 0,
    }
    return server


def _box(page, name: str):
    bar = page.locator(SELECTED)
    more = bar.locator("details.bar-more")
    if not more.evaluate("d => d.open"):
        more.locator("summary").click()
    more.locator(f".menu a[data-box-open='{name}']").click()
    box = page.locator(f"#{name}")
    box.wait_for(state="visible", timeout=3000)
    return box


@pytest.mark.parametrize("width", [390, 1280])
@pytest.mark.parametrize("act", ["visibility", "move"])
def test_select_all_leaves_out_the_package_the_page_hides(packaged: Server, width: int, act: str) -> None:
    from playwright.sync_api import sync_playwright

    ark = packaged.ark
    sid, exe = _link(packaged), _chromium()
    with sync_playwright() as p:
        browser, page, errors = _page(p, packaged, sid, width, "light", exe)
        open_page(page, f"{packaged.base}/decks?q=a")
        page.wait_for_function(HIDDEN)
        page.locator(".decks-select").click()
        bar = page.locator(SELECTED)
        bar.locator(".decks-all").click()
        assert bar.locator(".count").inner_text() == "3 selected"
        assert page.evaluate(TICKED) == "42,61,63"
        if act == "move":
            box = _box(page, "decks-bulk-move")
            box.locator("select[name=folder_id]").select_option("504")
        else:
            box = _box(page, "decks-bulk-vis")
        assert box.locator("[data-bulk-count]").inner_text() == "The 3 selected decks"
        box.locator("button[type=submit]").click()
        page.wait_for_url("**/decks?*ok=bulk*", timeout=15_000)
        if act == "move":
            assert ark.deck_folder[61] == 504 and ark.deck_folder[62] == 501
        else:
            assert ark.decks[61]["private"] is True and not ark.decks[62].get("private")
        assert errors == []
        browser.close()


def test_a_ticked_deck_is_unticked_when_the_page_hides_it(packaged: Server) -> None:
    from playwright.sync_api import sync_playwright

    sid, exe = _link(packaged), _chromium()
    with sync_playwright() as p:
        browser, page, errors = _page(p, packaged, sid, 1280, "light", exe)
        open_page(page, f"{packaged.base}/decks?q=a")
        page.wait_for_function(HIDDEN)
        page.locator(".decks-select").click()
        bar = page.locator(SELECTED)
        page.locator("#decks-list li[data-deck-id='61'] .chk").click()
        assert bar.locator(".count").inner_text() == "1 selected"
        for shown, ticked, count in (
            ("Packages", "62", "1 selected"),
            ("My decks", "42,61,63", "3 selected"),
        ):
            page.locator(".dkhead .hubseg a", has_text=shown).click()
            assert page.evaluate(TICKED) == ""
            assert bar.locator(".count").inner_text() == "0 selected"
            assert bar.locator(".decks-all").inner_text() == "Select all"
            bar.locator(".decks-all").click()
            assert page.evaluate(TICKED) == ticked
            assert bar.locator(".count").inner_text() == count
        assert page.locator("#decks-list li.sel.sh-off").count() == 0
        assert errors == []
        browser.close()


def test_no_deck_is_ticked_after_back_while_select_is_off(packaged: Server) -> None:
    from playwright.sync_api import sync_playwright

    sid, exe = _link(packaged), _chromium()
    with sync_playwright() as p:
        browser, page, errors = _page(p, packaged, sid, 1280, "light", exe)
        open_page(page, f"{packaged.base}/decks?q=a")
        page.wait_for_function(HIDDEN)
        page.locator(".decks-select").click()
        page.locator("#decks-list li[data-deck-id='61'] .chk").click()
        assert page.evaluate(TICKED) == "61"
        open_page(page, f"{packaged.base}/")
        page.go_back(wait_until="load")
        page.wait_for_timeout(1000)
        on = page.evaluate("() => document.body.classList.contains('decks-selecting')")
        assert page.evaluate(TICKED) == ("61" if on else "")
        assert errors == []
        browser.close()
