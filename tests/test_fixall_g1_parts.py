from __future__ import annotations

import re
from typing import Any

from mtg_gateway import theme
from mtg_gateway.mana import mana_html

from . import waits


def test_the_two_costs_of_a_two_part_card_are_told_apart() -> None:
    got = re.sub(r"<i class='([^']*)'.*?</i>", r"[\1]", mana_html(" // ".join(("{1}{R}", "{1}{U}"))))
    assert got == (
        "<span class='mana'>[pip pip-g][pip pip-R]<span class='sep'>//</span>[pip pip-g][pip pip-U]</span>"
    )
    assert "//" not in mana_html("{2}{G}") and mana_html("//") == ""


def test_a_cell_with_a_control_is_centred_in_a_stacked_row() -> None:
    assert ".x > .cel:has(button,input,select){align-items:center}" in theme.stack_css(".x", 60).replace(
        ".x > .tr", ".x"
    ) or re.search(r"> \.cel:has\(button,input,select\)\{align-items:center\}", theme.stack_css(".x", 60))


def test_a_page_still_being_read_is_followed_when_its_scripts_are_off() -> None:
    from playwright.sync_api import sync_playwright

    from .test_scan_browser import _chromium_path

    frame = "<main data-late='/late/k' data-href='/decks?late=k'>"
    "<noscript><a href='/decks?late=k'>Go on</a></noscript></main>"

    def serve(route: Any) -> None:
        body = "<main id='done'>Decks</main>" if "late=k" in route.request.url else frame
        route.fulfill(content_type="text/html", body=body)

    exe = _chromium_path()
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--no-sandbox"], **({"executable_path": exe} if exe else {}))
        page = browser.new_context(java_script_enabled=False).new_page()
        page.route("http://app.test/**", serve)
        page.goto("http://app.test/decks")
        waits.page_ready(page, timeout=6000)
        assert page.locator("#done").inner_text() == "Decks"
        browser.close()
