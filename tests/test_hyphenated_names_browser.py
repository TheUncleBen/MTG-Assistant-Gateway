"""The owner's pass-4 answer Q4: text wraps normally and the only glue is targeted, among it U+2011,
the non-breaking hyphen, inside hyphenated card names, so "Lim-Dûl's Vault" never wraps as "Lim-" /
"Dûl's". static/topbar.js draws the name with U+2011 wherever an element names its card in
data-card (and the card viewer's title through MtgNbName); the card's name for scripts and the
gateway, data-card, keeps its plain hyphen. Skipped without a Chromium build."""

from __future__ import annotations

from pathlib import Path

import pytest

from .test_cardsearch_browser import _chromium

pytest.importorskip("playwright")

TOPBAR = Path(__file__).resolve().parents[1] / "src" / "mtg_gateway" / "static" / "topbar.js"
NAME = "Lim-Dûl's Vault"


def test_a_hyphenated_card_name_never_breaks_at_its_hyphen() -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 360, "height": 640})
        # a column just wider than "Dûl's", so a plain hyphen would end the first line at "Lim-"
        page.set_content(
            "<!doctype html><body style='margin:0;font:16px sans-serif'>"
            f"<ul><li data-card=\"{NAME}\"><span class='nm' style='display:block;width:4.2em'>{NAME}</span>"
            "</li></ul><p id='later'></p></body>"
        )
        page.add_script_tag(path=str(TOPBAR))
        page.wait_for_function("() => !!window.MtgNbName")
        nm = page.locator("li .nm")
        assert nm.inner_text() == NAME.replace("-", "‑")
        assert page.locator("li").get_attribute("data-card") == NAME  # the name scripts read
        # "Lim‑Dûl's" stays on one line: the first line holds the whole hyphenated word
        first = nm.evaluate(
            "e => { const t = e.firstChild, r = document.createRange(); r.setStart(t, 0); r.setEnd(t, 7);"
            " const rs = [...r.getClientRects()].filter(q => q.width > 0);"
            " return Math.max(...rs.map(q => q.top)) - Math.min(...rs.map(q => q.top)); }"
        )
        assert first < 2, first
        # a card drawn later (a list read after the page) gets the same
        page.evaluate(
            "n => { const li = document.createElement('li'); li.setAttribute('data-card', n);"
            " li.id = 'new'; li.textContent = n; document.querySelector('ul').appendChild(li); }",
            NAME,
        )
        page.wait_for_function("() => document.getElementById('new').textContent.includes('\\u2011')")
        assert page.evaluate("() => window.MtgNbName('Will-o\\'-the-Wisp')") == "Will‑o'‑the‑Wisp"
        # a joined word wider than its whole line goes back to the plain hyphen, the one place it
        # may break: a break inside a word is the one error ("Maro-Sorcerer" in a narrow column)
        page.evaluate(
            "() => { const li = document.createElement('li'); li.id = 'narrow';"
            " li.setAttribute('data-card', 'Molimo, Maro-Sorcerer');"
            " li.style.cssText = 'width:5em;overflow-wrap:break-word';"
            " li.textContent = 'Molimo, Maro-Sorcerer'; document.querySelector('ul').appendChild(li); }"
        )
        # the swap runs on the add (a microtask), the measure on the next frame: two frames on
        page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
        assert page.locator("#narrow").inner_text() == "Molimo, Maro-Sorcerer"
        # ... and joined again once the line is wide enough
        page.evaluate(
            "() => { document.getElementById('narrow').style.width = '20em';"
            " window.dispatchEvent(new Event('resize')); }"
        )
        page.wait_for_function("() => document.getElementById('narrow').textContent.includes('\\u2011')")
        browser.close()
