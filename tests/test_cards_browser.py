"""The four in-chat cards of cards.py in a real browser, driven by a fake host that speaks the MCP
Apps postMessage protocol. The gateway's signed links and Scryfall are answered by the test, so
the cards draw their data, the person's taps go to the assistant as model context, and hostile
text stays text. Set MTG_CARD_SHOTS=<dir> to also save screenshots at phone, fold and desktop
widths in light and dark."""

from __future__ import annotations

import json
import os
import struct
import zlib
from pathlib import Path

import pytest

from mtg_gateway.cards import card_html
from mtg_gateway.modes import MODE_LABELS
from mtg_gateway.scan.bulk import as_of_line

from .test_consent_browser import _chromium_or_skip, _launch
from .waits import frame, settled

pytest.importorskip("playwright")

LINK = "https://mtg.test/cards/data/tok-1"


def png(width: int, height: int) -> bytes:
    """A grey PNG of the given size, made here so a picture has a real size without any network
    (the one this file carried before was cut short, so every picture quietly failed to load)."""
    raw = b"".join(b"\x00" + b"\x80" * (3 * width) for _ in range(height))

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


# A 5x7 grey PNG, so pictures have a size without any network.
PNG = png(5, 7)

HOST = """<!DOCTYPE html><html><body style="margin:0;background:%s">
<iframe id="f" sandbox="allow-scripts" style="width:%dpx;height:10px;border:0"></iframe>
<script>
window.log = [];
var frame = document.getElementById("f");
window.addEventListener("message", (ev) => {
  const m = ev.data; if (!m || m.jsonrpc !== "2.0") return;
  window.log.push(m);
  const send = (x) => frame.contentWindow.postMessage(x, "*");
  if (m.method === "ui/initialize") {
    send({jsonrpc: "2.0", id: m.id, result: {
      protocolVersion: "2026-01-26", hostInfo: {name: "fake", version: "0"},
      hostCapabilities: {openLinks: {}, serverTools: {}},
      hostContext: Object.assign({theme: "%s", platform: "web", displayMode: "inline",
                    safeAreaInsets: {top: 0, right: 0, bottom: 0, left: 0}}, window.hostExtra || {})}});
  } else if (m.method === "ui/notifications/initialized") {
    send({jsonrpc: "2.0", method: "ui/notifications/tool-result", params: window.toolResult});
  } else if (m.method === "ui/notifications/size-changed") {
    frame.style.height = Math.min(30000, m.params.height) + "px";
  } else if (m.method === "ui/open-link" || m.method === "ui/update-model-context" ||
             m.method === "ui/request-display-mode") {
    send({jsonrpc: "2.0", id: m.id, result: {}});
  } else if (m.id !== undefined && m.method) {
    send({jsonrpc: "2.0", id: m.id, error: {code: -32601, message: "nope"}});
  }
});
</script></body></html>"""

PRINTINGS = {
    "ok": True,
    "oracle_id": "o-1",
    "cards": [
        {
            "name": "Sol Ring",
            "set": "cmm",
            "set_name": "Commander Masters",
            "collector_number": "411",
            "released_at": "2023-08-04",
            "finishes": ["nonfoil", "foil"],
            "scryfall_id": "s-1",
            "scryfall_uri": "https://scryfall.com/card/cmm/411",
            "image_small": "https://cards.scryfall.io/small/front/1.jpg",
        },
        {
            "name": "Sol Ring",
            "set": "sld",
            "set_name": "Secret Lair <b>Drop</b>",
            "collector_number": "1",
            "released_at": "2022-01-01",
            "finishes": ["foil"],
            "scryfall_id": "s-2",
            "scryfall_uri": "https://scryfall.com/card/sld/1",
            "image_small": "https://cards.scryfall.io/small/front/2.jpg",
        },
        {
            "name": "Sol Ring",
            "set": "cmr",
            "set_name": "Commander Legends",
            "collector_number": "472",
            "released_at": "2020-11-20",
            "finishes": ["nonfoil", "etched"],
            "scryfall_id": "s-3",
            "scryfall_uri": "https://scryfall.com/card/cmr/472",
            "image_small": "https://cards.scryfall.io/small/front/3.jpg",
        },
    ],
    "has_more": False,
    "total_cards": 3,
}

DECK = {
    "ok": True,
    "id": "42",
    "name": "Sample <b>Deck</b>",
    "owner": "alice",
    "format": "commander",
    "url": "https://archidekt.com/decks/42",
    "gateway_url": "https://mtg.test/decks/42",
    "card_count": 4,
    "side_count": 1,
    "commanders": ["Aesi, Tyrant of Gyre Strait"],
    "colour_identity": ["G", "U"],
    "curve": {"1": 1, "3": 1, "6": 1},
    "categories": [
        {
            "name": "Commander",
            "count": 1,
            "in_deck": True,
            "cards": [
                {
                    "name": "Aesi, Tyrant of Gyre Strait",
                    "qty": 1,
                    "set": "cmr",
                    "cn": "275",
                    "finish": "",
                    "uid": "u-aesi",
                    "mana": "{4}{G}{U}",
                    "mv": 6,
                    "type": "Legendary Creature",
                    "price": 1.5,
                    "in_deck": True,
                }
            ],
        },
        {
            "name": "Ramp",
            "count": 3,
            "in_deck": True,
            "cards": [
                {
                    "name": "Sol Ring",
                    "qty": 1,
                    "set": "cmm",
                    "cn": "411",
                    "finish": "foil",
                    "uid": "u-sol",
                    "mana": "{1}",
                    "mv": 1,
                    "type": "Artifact",
                    "in_deck": True,
                },
                {
                    "name": "Cultivate <img src=x onerror=alert(1)>",
                    "qty": 2,
                    "set": "",
                    "cn": "",
                    "finish": "",
                    "uid": "",
                    "mana": "{2}{G}",
                    "mv": 3,
                    "type": "Sorcery",
                    "in_deck": True,
                },
            ],
        },
        {
            "name": "Maybeboard",
            "count": 1,
            "in_deck": False,
            "cards": [
                {
                    "name": "Island",
                    "qty": 1,
                    "set": "",
                    "cn": "",
                    "finish": "",
                    "uid": "",
                    "mana": "",
                    "mv": 0,
                    "type": "Land",
                    "in_deck": False,
                }
            ],
        },
    ],
}

ROWS = [
    {
        "input_name": "Sol Ring",
        "quantity": 2,
        "status": "exact",
        "note": "",
        "suggestions": [],
        "foil": False,
        "card": {
            "name": "Sol Ring",
            "set": "cmm",
            "collector_number": "411",
            "scryfall_id": "s-1",
            "image_small": "https://cards.scryfall.io/small/front/1.jpg",
        },
    },
    {
        "input_name": "Cultivatz",
        "quantity": 1,
        "status": "ambiguous",
        "note": "two names fit",
        "suggestions": ["Cultivate", "Cultivatx"],
        "foil": False,
        "card": None,
    },
    {
        "input_name": "Islnad <img src=x onerror=alert(1)>",
        "quantity": 3,
        "status": "fuzzy",
        "note": "name corrected",
        "suggestions": [],
        "foil": True,
        "card": {"name": "Island", "set": "", "collector_number": "", "scryfall_id": "", "image_small": ""},
    },
]


def _route(page, deck: dict | None = None, printings: dict | None = None):
    def link(route):
        body = deck if deck is not None else printings
        route.fulfill(status=200, content_type="application/json", body=json.dumps(body))

    def scryfall_api(route):
        url = route.request.url
        if "format=image" in url or "cards.scryfall.io" in url:
            route.fulfill(status=200, content_type="image/png", body=PNG)
        else:
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps(
                    {
                        "object": "card",
                        "name": "Sol Ring",
                        "mana_cost": "{1}",
                        "type_line": "Artifact",
                        "oracle_text": "{T}: Add {C}{C}. <b>not markup</b>",
                    }
                ),
            )

    page.route("https://mtg.test/cards/data/*", link)
    page.route("https://api.scryfall.com/**", scryfall_api)
    page.route("https://cards.scryfall.io/**", scryfall_api)


def _open(
    page, name: str, result: dict, *, width: int = 600, theme: str = "dark", host_extra: dict | None = None
):
    page.set_content(HOST % ("#262624" if theme == "dark" else "#ffffff", width, theme))
    page.evaluate("(r) => { window.toolResult = r; }", result)
    page.evaluate("(x) => { window.hostExtra = x; }", host_extra or {})
    page.evaluate(
        "(html) => { document.getElementById('f').srcdoc = html; }", card_html(name, "https://mtg.test")
    )
    page.wait_for_function(
        "() => window.log.some(m => m.method === 'ui/notifications/initialized')", timeout=10_000
    )
    return page.frame_locator("#f")


def _calls(page, method: str) -> list[dict]:
    return [m for m in page.evaluate("() => window.log") if m.get("method") == method]


def _shot(page, name: str) -> None:
    where = os.environ.get("MTG_CARD_SHOTS")
    if where:
        Path(where).mkdir(parents=True, exist_ok=True)
        # the card's frame drawn: a card put in by srcdoc is laid out before its first paint, and
        # a picture taken then was the host's empty background (pass 3: 18 of 30 were blank)
        for f in page.frames:
            frame(f)
        page.screenshot(path=str(Path(where) / f"{name}.png"), full_page=True)


def test_printings_card_lists_pictures_filters_and_sends_the_pick_to_the_assistant() -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_or_skip()
    with sync_playwright() as p:
        browser = _launch(p, exe)
        try:
            page = browser.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            _route(page, printings=PRINTINGS)
            summary = {
                "ok": True,
                "oracle_id": "o-1",
                "name": "Sol Ring",
                "total_cards": 3,
                "has_more": False,
            }
            card = _open(
                page,
                "printings-card",
                {
                    "structuredContent": summary,
                    "_meta": {"mtg/card": {"link": LINK, "name": "Sol Ring", "oracle_id": "o-1", "total": 3}},
                },
            )
            card.locator(".tile").nth(2).wait_for()
            assert card.locator("#title").inner_text().replace("\xa0", " ") == "Printings of Sol Ring"
            assert card.locator("#count").inner_text().replace("\xa0", " ").lower() == "3 printings"
            assert card.locator(".tile").count() == 3 and card.locator(".tile img").count() == 3
            # Set names are data: the hostile one is text in the tile's label.
            assert "Secret Lair <b>Drop</b>" in card.locator(".tile").nth(1).get_attribute("aria-label")
            assert "foil only" in card.locator(".tile").nth(1).inner_text().replace("\xa0", " ")
            # No fullscreen offered by this host: no Expand button.
            assert card.locator("#expand").get_attribute("class") == "small hidden"
            _shot(page, "printings-dark-600")
            # Filter by set name or code, and by finish.
            card.locator("#filter").fill("legends")
            assert card.locator(".tile").count() == 1 and "CMR" in card.locator(
                ".tile"
            ).first.inner_text().replace("\xa0", " ")
            card.locator("#filter").fill("")
            # the finish filter is the card's own chip row, never the host's native list
            assert card.locator("select").count() == 0
            card.locator("#finish button[data-finish=etched]").click()
            assert (
                card.locator("#finish button[aria-pressed=true]").inner_text().replace("\xa0", " ")
                == "Etched"
            )
            assert card.locator(".tile").count() == 1
            card.locator("#finish button[data-finish='']").click()
            assert card.locator(".tile").count() == 3
            # Tap one: it shows big, and Use this printing picks it; it is marked, the status says
            # so, and the assistant hears the pick (test_cards_pickers_browser has the detail view).
            card.locator(".tile").nth(0).click()
            card.locator("#use").click()
            card.locator("#status.ok").wait_for()
            assert "Picked: Sol Ring" in card.locator("#status").inner_text().replace("\xa0", " ")
            assert card.locator(".tile.picked").count() == 1
            page.wait_for_function(
                "() => window.log.some(m => m.method === 'ui/update-model-context')", timeout=5_000
            )
            told = _calls(page, "ui/update-model-context")[-1]["params"]["content"][0]["text"]
            assert (
                'set_code "cmm"' in told and 'collector_number "411"' in told and "Commander Masters" in told
            )
            assert (
                card.locator("#actions a.link", has_text="Open the picked printing on Scryfall").count() == 1
            )
            card.locator("#actions a.link").click()
            page.wait_for_function("() => window.log.some(m => m.method === 'ui/open-link')", timeout=5_000)
            assert _calls(page, "ui/open-link")[0]["params"] == {"url": "https://scryfall.com/card/cmm/411"}
            # A host that offers fullscreen gets an Expand button that asks for it.
            card = _open(
                page,
                "printings-card",
                {"structuredContent": summary, "_meta": {"mtg/card": {"link": LINK}}},
                host_extra={"availableDisplayModes": ["inline", "fullscreen"]},
            )
            card.locator(".tile").first.wait_for()
            card.locator("#expand:not(.hidden)").click()
            page.wait_for_function(
                "() => window.log.some(m => m.method === 'ui/request-display-mode')", timeout=5_000
            )
            assert _calls(page, "ui/request-display-mode")[0]["params"] == {"mode": "fullscreen"}
            # Without a link (the card switched off server-side, or an old result) the card says where
            # the list is.
            card = _open(page, "printings-card", {"structuredContent": summary})
            card.locator("#status:not(.hidden)").wait_for()
            assert "assistant's message" in card.locator("#status").inner_text().replace("\xa0", " ")
            # An error result shows the message.
            card = _open(
                page,
                "printings-card",
                {"structuredContent": {"ok": False, "error": "not_found", "message": "no card found"}},
            )
            card.locator("#status.err").wait_for()
            assert "no card found" in card.locator("#status").inner_text().replace("\xa0", " ")
            assert not errors, errors
        finally:
            browser.close()


def test_picker_card_keeps_drops_and_picks_then_tells_the_assistant() -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_or_skip()
    with sync_playwright() as p:
        browser = _launch(p, exe)
        try:
            page = browser.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            _route(page, printings=PRINTINGS)
            card = _open(
                page,
                "picker-card",
                {"structuredContent": {"ok": True, "cards": []}, "_meta": {"mtg/card": {"rows": ROWS}}},
            )
            card.locator(".row").nth(2).wait_for()
            rows = card.locator("#rows > .row")
            assert (
                rows.count() == 3
                and card.locator("#count").inner_text().replace("\xa0", " ").lower() == "3 rows"
            )
            assert "Islnad <img src=x onerror=alert(1)>" in rows.nth(2).inner_text().replace(
                "\xa0", " "
            )  # text, not markup
            assert "corrected" in rows.nth(2).inner_text().replace("\xa0", " ") and "foil" in rows.nth(
                2
            ).inner_text().replace("\xa0", " ")
            assert "which one?" in rows.nth(1).inner_text().replace("\xa0", " ")
            # Four things across one line: the tick, the picture, the name and the count (the count
            # must not wrap under the tick).
            tick, qty = (
                rows.nth(0).locator("input.check").bounding_box(),
                rows.nth(0).locator(".qty").bounding_box(),
            )
            assert tick and qty and qty["x"] > tick["x"] and abs(qty["y"] - tick["y"]) < tick["height"]
            assert rows.nth(1).locator(".sugg .tile").count() == 2
            assert rows.nth(1).locator("input.check").is_disabled()  # nothing to keep until a pick
            assert "not recognized" in card.locator("#note").inner_text().replace("\xa0", " ")
            _shot(page, "picker-dark-600")
            # Pick a suggestion, untick the fuzzy row, confirm.
            rows.nth(1).locator(".sugg .tile").first.click()
            rows = card.locator("#rows > .row")
            assert (
                "picked" in rows.nth(1).inner_text().replace("\xa0", " ")
                and rows.nth(1).locator("input.check").is_checked()
            )
            rows.nth(2).locator("input.check").uncheck()
            card.locator("#use").click()
            card.locator("#status.ok").wait_for()
            page.wait_for_function(
                "() => window.log.some(m => m.method === 'ui/update-model-context')", timeout=5_000
            )
            told = _calls(page, "ui/update-model-context")[-1]["params"]["content"][0]["text"]
            assert '2 "Sol Ring" ("CMM") "411"' in told and '1 "Cultivate"' in told
            assert 'Left out: "Island"' in told
            assert 'the name read as "Cultivatz" is "Cultivate"' in told
            assert card.locator("#use").count() == 0  # confirmed once; the assistant has the list
            assert card.locator("input.check").first.is_disabled()
            assert not errors, errors
        finally:
            browser.close()


def test_deck_card_groups_by_category_and_shows_rules_text_on_tap() -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_or_skip()
    with sync_playwright() as p:
        browser = _launch(p, exe)
        try:
            page = browser.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            _route(page, deck=DECK)
            card = _open(
                page,
                "deck-card",
                {
                    "structuredContent": {"ok": True, "name": "Sample <b>Deck</b>"},
                    "_meta": {"mtg/card": {"link": LINK, "name": "Sample <b>Deck</b>"}},
                },
            )
            card.locator(".row.cardrow").nth(3).wait_for()
            assert card.locator("#title").inner_text().replace("\xa0", " ") == "Sample <b>Deck</b>"
            assert card.locator("#count").inner_text().replace("\xa0", " ").lower() == "4 cards + 1 aside"
            assert card.locator(".row.group").count() == 3 and card.locator(".row.cardrow").count() == 4
            assert (
                "not in deck" in card.locator(".row.group").nth(2).inner_text().replace("\xa0", " ").lower()
            )
            assert "Cultivate <img src=x onerror=alert(1)>" in card.locator(".row.cardrow").nth(
                2
            ).inner_text().replace("\xa0", " ")
            assert (
                "Commander:" in card.locator("#stat").inner_text().replace("\xa0", " ")
                and card.locator(".curve span").count() == 8
            )
            assert card.locator(".pips span").count() == 2
            _shot(page, "deck-dark-600")
            # Collapse a category, find a card, switch to pictures.
            card.locator(".row.group").nth(1).click()
            assert card.locator(".row.cardrow").count() == 2
            card.locator("#filter").fill("sol")
            assert card.locator(".row.cardrow").count() == 1
            card.locator("#filter").fill("")
            card.locator("#viewbtn").click()
            card.locator("#grid .tile").first.wait_for()
            # one toggle, its word kept and its state pressed (settled item 52 of loop pass 4)
            assert (
                card.locator("#grid .tile").count() >= 2
                and card.locator("#viewbtn").inner_text().replace("\xa0", " ") == "Pictures"
                and card.locator("#viewbtn").get_attribute("aria-pressed") == "true"
            )
            _shot(page, "deck-pictures-dark-600")
            card.locator("#viewbtn").click()
            # Tap a card: the large picture and the rules text, fetched from Scryfall by the card.
            card.locator(".row.cardrow").first.click()
            card.locator("#detail:not(.hidden)").wait_for()
            card.locator("#dtext", has_text="Add {C}{C}").wait_for(timeout=5_000)
            assert "<b>not markup</b>" in card.locator("#dtext").inner_text().replace("\xa0", " ")
            assert card.locator("#dname").inner_text().replace("\xa0", " ").startswith("1× ")
            _shot(page, "deck-detail-dark-600")
            card.locator("#close").click()
            assert card.locator("#detail").get_attribute("class") == "detail hidden"
            card.locator("a.link", has_text="Open in the app").click()
            page.wait_for_function("() => window.log.some(m => m.method === 'ui/open-link')", timeout=5_000)
            assert _calls(page, "ui/open-link")[0]["params"] == {"url": "https://mtg.test/decks/42"}
            # The link refused (expired): the card says so instead of hanging.
            page.unroute("https://mtg.test/cards/data/*")
            page.route(
                "https://mtg.test/cards/data/*",
                lambda r: r.fulfill(
                    status=404,
                    content_type="application/json",
                    body=json.dumps(
                        {
                            "ok": False,
                            "error": "expired",
                            "message": "This card's link is no longer valid; ask for the data again.",
                        }
                    ),
                ),
            )
            card = _open(
                page,
                "deck-card",
                {"structuredContent": {"ok": True, "name": "X"}, "_meta": {"mtg/card": {"link": LINK}}},
            )
            card.locator("#status.err").wait_for()
            assert "no longer valid" in card.locator("#status").inner_text().replace("\xa0", " ")
            assert not errors, errors
        finally:
            browser.close()


def test_deck_card_draws_the_deck_from_the_result_with_no_connection_to_the_gateway() -> None:
    """A host whose sandbox lets the card reach no server but the picture hosts (ChatGPT, as seen):
    the deck rides in the result's _meta, so the card draws it and never calls the gateway."""
    from playwright.sync_api import sync_playwright

    exe = _chromium_or_skip()
    with sync_playwright() as p:
        browser = _launch(p, exe)
        try:
            page = browser.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            _route(page)
            gateway_calls: list[str] = []
            page.unroute("https://mtg.test/cards/data/*")

            def blocked(route):
                gateway_calls.append(route.request.url)
                route.abort()

            page.route("https://mtg.test/**", blocked)
            card = _open(
                page,
                "deck-card",
                {
                    "structuredContent": {"ok": True, "name": "Sample <b>Deck</b>"},
                    "_meta": {"mtg/card": {"link": LINK, "name": "Sample <b>Deck</b>", "deck": DECK}},
                },
            )
            card.locator(".row.cardrow").nth(3).wait_for(timeout=5_000)
            assert card.locator("#count").inner_text().replace("\xa0", " ").lower() == "4 cards + 1 aside"
            assert card.locator(".row.group").count() == 3 and card.locator(".row.cardrow").count() == 4
            assert "Commander:" in card.locator("#stat").inner_text().replace("\xa0", " ")
            assert card.locator("#status").get_attribute("class") == "status hidden"
            assert gateway_calls == []
            # Without the deck in the result the card still falls back to the link, and says so
            # when that cannot be reached.
            card = _open(
                page,
                "deck-card",
                {"structuredContent": {"ok": True, "name": "X"}, "_meta": {"mtg/card": {"link": LINK}}},
            )
            card.locator("#status.err").wait_for()
            assert "no connection to the gateway" in card.locator("#status").inner_text().replace("\xa0", " ")
            assert gateway_calls and gateway_calls[0].startswith(LINK)
            assert not errors, errors
        finally:
            browser.close()


def test_account_card_points_at_what_is_missing() -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_or_skip()
    with sync_playwright() as p:
        browser = _launch(p, exe)
        try:
            page = browser.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            status = {
                "linked": False,
                "archidekt_username": None,
                "writes_enabled": True,
                "account_page": "https://mtg.test/account",
                "approval_mode": "manual",
                "approval_mode_label": MODE_LABELS["manual"],
                "approval_mode_note": "Every change waits for your press. Change it on the account page.",
            }
            card = _open(page, "account-card", {"structuredContent": status})
            card.locator("#open").wait_for()
            assert card.locator("#state").inner_text().replace("\xa0", " ").lower() == "setup needed"
            assert "link your Archidekt account" in card.locator("#summary").inner_text().replace("\xa0", " ")
            assert (
                card.locator("#open").inner_text().replace("\xa0", " ")
                == "Link Archidekt on the Account page"
            )
            assert "Ask me every time" in card.locator("#facts").inner_text().replace("\xa0", " ")
            _shot(page, "account-dark-600")
            card.locator("#open").click()
            page.wait_for_function("() => window.log.some(m => m.method === 'ui/open-link')", timeout=5_000)
            assert _calls(page, "ui/open-link")[0]["params"] == {"url": "https://mtg.test/account"}
            ready = {**status, "linked": True, "archidekt_username": "alice <b>x</b>", "name": "Alice"}
            card = _open(page, "account-card", {"structuredContent": ready})
            card.locator("#open").wait_for()
            assert card.locator("#state").inner_text().replace("\xa0", " ").lower() == "ready"
            assert "alice <b>x</b>" in card.locator("#facts").inner_text().replace(
                "\xa0", " "
            ) and "Alice" in card.locator("#facts").inner_text().replace("\xa0", " ")
            assert card.locator("#open").inner_text().replace("\xa0", " ") == "Open the Account page"
            # the mode's label is account_status's, the words the Account page and the Guide use
            semi = {
                **ready,
                "approval_mode": "semi",
                "approval_mode_label": MODE_LABELS["semi"],
                "approval_mode_note": None,
            }
            for width, theme in ((380, "light"), (380, "dark"), (700, "light"), (700, "dark")):
                card = _open(page, "account-card", {"structuredContent": semi}, width=width, theme=theme)
                card.locator("#open").wait_for()
                assert "Apply low-risk changes without asking" in card.locator("#facts").inner_text().replace(
                    "\xa0", " "
                )
                fit = page.frames[1].evaluate(
                    "() => [document.documentElement.scrollWidth, document.documentElement.clientWidth]"
                )
                assert fit[0] <= fit[1], (width, theme, fit)
                _shot(page, f"account-semi-{theme}-{width}")
            # writes off: the shared refusal wording, no setting name
            card = _open(page, "account-card", {"structuredContent": {**ready, "writes_enabled": False}})
            card.locator("#open").wait_for()
            assert "Archidekt writes" in card.locator("#facts").inner_text().replace("\xa0", " ")
            text = card.locator("#summary").inner_text().replace("\xa0", " ")
            assert "switch Archidekt writes on" in text and "MTG_" not in text, text
            # whoami's shape works too (a name, the version and the account page; nothing else).
            who = {
                "signed_in": True,
                "name": "Alice",
                "gateway_version": "0.7.9",
                "account_page": "https://mtg.test/account",
            }
            card = _open(page, "account-card", {"structuredContent": who})
            card.locator("#open").wait_for()
            facts = card.locator("#facts").inner_text().replace("\xa0", " ")
            assert "Alice" in facts and "version 0.7.9" in facts
            assert not errors, errors
        finally:
            browser.close()


@pytest.mark.skipif(not os.environ.get("MTG_CARD_SHOTS"), reason="screenshots only on request")
def test_screenshots_at_phone_fold_and_desktop_widths_light_and_dark() -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_or_skip()
    with sync_playwright() as p:
        browser = _launch(p, exe)
        try:
            for theme in ("light", "dark"):
                for label, width in (("phone", 360), ("fold", 672), ("desktop", 1100)):
                    page = browser.new_page(viewport={"width": width + 16, "height": 900})
                    _route(page, printings=PRINTINGS)
                    card = _open(
                        page,
                        "printings-card",
                        {
                            "structuredContent": {"ok": True, "name": "Sol Ring", "total_cards": 3},
                            "_meta": {"mtg/card": {"link": LINK}},
                        },
                        width=width,
                        theme=theme,
                    )
                    card.locator(".tile").nth(2).wait_for()
                    card.locator(".tile").first.click()
                    settled(page.frames[1])
                    _shot(page, f"printings-{theme}-{label}")
                    card = _open(
                        page,
                        "picker-card",
                        {"structuredContent": {"ok": True}, "_meta": {"mtg/card": {"rows": ROWS}}},
                        width=width,
                        theme=theme,
                    )
                    card.locator(".row").nth(2).wait_for()
                    settled(page.frames[1])
                    _shot(page, f"picker-{theme}-{label}")
                    page.unroute("https://mtg.test/cards/data/*")
                    _route(page, deck=DECK)
                    card = _open(
                        page,
                        "deck-card",
                        {
                            "structuredContent": {"ok": True, "name": "Sample Deck"},
                            "_meta": {"mtg/card": {"link": LINK}},
                        },
                        width=width,
                        theme=theme,
                    )
                    card.locator(".row.cardrow").nth(3).wait_for()
                    settled(page.frames[1])
                    _shot(page, f"deck-{theme}-{label}")
                    card.locator(".row.cardrow").first.click()
                    card.locator("#dtext", has_text="Add").wait_for()
                    _shot(page, f"deck-detail-{theme}-{label}")
                    card = _open(
                        page,
                        "account-card",
                        {
                            "structuredContent": {
                                "linked": False,
                                "writes_enabled": True,
                                "account_page": "https://mtg.test/account",
                                "approval_mode": "manual",
                            }
                        },
                        width=width,
                        theme=theme,
                    )
                    card.locator("#open").wait_for()
                    settled(page.frames[1])
                    _shot(page, f"account-{theme}-{label}")
                    page.close()
        finally:
            browser.close()


# -- the display-only cards: compare_decks, deck_stats, list_my_decks / search_decks, get_scan_session

HOSTILE = "<img src=x onerror=alert(1)>"

COMPARE = {
    "ok": True,
    "added": [{"name": "Arcane Signet " + HOSTILE, "quantity": 1}, {"name": "Cultivate", "quantity": 2}],
    "removed": [{"name": "Acidic Slime", "quantity": 1}],
    "changed": [{"name": "Forest", "before": 15, "after": 14}],
    "summary": {
        "before_size": 100,
        "after_size": 101,
        "cut": 1,
        "added": 3,
        "kept": 96,
        "cut_pct": 1,
        "added_pct": 3,
        "basic_land_changes": [{"name": "Forest", "before": 15, "after": 14}],
    },
    "a": {
        "id": "42",
        "name": "Deck A " + HOSTILE,
        "owner": "alice",
        "format": "commander",
        "card_count": 100,
    },
    "b": {
        "id": "43",
        "name": "A very long deck name " * 6,
        "owner": "amy",
        "format": "commander",
        "card_count": 101,
    },
    "stats_delta": {
        "card_count": 1,
        "land_count": -1,
        "average_mana_value": 0.12,
        "price_total": 3.5,
        "tutors": 0,
    },
}

STATS = {
    "ok": True,
    "deck": {
        "id": "42",
        "name": "Sample " + HOSTILE,
        "owner": "alice",
        "url": "https://archidekt.com/decks/42",
        "format": "commander",
        "card_count": 100,
    },
    "stats": {
        "card_count": 100,
        "distinct": 64,
        "land_count": 37,
        "nonland_count": 63,
        "average_mana_value": 3.12,
        "mana_curve": {"0": 1, "1": 8, "2": 14, "3": 15, "4": 11, "5": 7, "6": 4, "7+": 3},
        "color_pips": {"G": 30, "U": 22},
        "mana_sources": {"G": 20, "U": 16, "C": 3},
        "price_total": 412.5,
        "priced_cards": 64,
        "format": "commander",
        "game_changers": ["Cyclonic Rift"],
        "tutors": 2,
        "extra_turns": 0,
        "mass_land_denial": 0,
        "salt_total": 12.4,
        "commanders": ["Aesi " + HOSTILE],
        "color_identity": ["G", "U"],
        "bracket_estimate": {"bracket": 3, "kind": "estimate", "basis": ["1 game changer"]},
        "archidekt_bracket": 2,
        "checks": {
            "problems": [
                "bracket set to 2 but the cards suggest at least 3 (estimate)",
                "Banned: " + HOSTILE,
            ],
            "ok": False,
            "legal": False,
        },
    },
}

MY_DECKS = {
    "ok": True,
    "count": 2,
    "decks": [
        {
            "id": "42",
            "name": "Sample " + HOSTILE,
            "format": 3,
            "format_name": "commander",
            "private": True,
            "colors": {"G": 14, "U": 12},
            "size": 100,
            "bracket": 3,
            "folder": "Cube",
            "featured_scryfall_id": "6511f317-bd38-46d0-b800-7125a3f420da",
            "owner": "alice",
            "url": "https://archidekt.com/decks/42",
        },
        {
            "id": "44",
            "name": "x" * 90,
            "format": 1,
            "format_name": None,
            "owner": "alice",
            "colors": {},
            "url": "https://archidekt.com/decks/44",
            "featured_scryfall_id": None,
        },
    ],
}

SEARCH = {
    "ok": True,
    "decks": [
        {
            "id": "7",
            "name": "Public deck",
            "format_name": "modern",
            "owner": "amy " + HOSTILE,
            "colors": {"R": 3},
            "size": 60,
            "featured_scryfall_id": None,
            "url": "https://archidekt.com/decks/7",
            "gateway_url": "https://mtg.test/decks/7",
        }
    ],
    "count": 1000,
    "has_more": True,
    "page": 1,
}

SCAN = {
    "ok": True,
    "id": "scan_1",
    "name": "Binder " + HOSTILE,
    "status": "open",
    "item_count": 3,
    "card_count": 4,
    "unresolved": 1,
    "items": [
        {
            "quantity": 2,
            "name": "Sol Ring",
            "status": "exact",
            "note": "",
            "card": {"name": "Sol Ring", "scryfall_id": "s-1", "set": "cmm", "collector_number": "411"},
        },
        {
            "quantity": 1,
            "name": "Islnad",
            "status": "fuzzy",
            "note": "name corrected",
            "card": {"name": "Island", "scryfall_id": "s-2", "set": "dmu", "collector_number": "262"},
        },
        {"quantity": 1, "name": "Zzyzx " + HOSTILE, "status": "not_found", "note": "", "card": None},
    ],
    "decklist_text": "2 Sol Ring\n1 Island",
    "changes": [],
}


def _fits(card) -> None:
    """No horizontal scroll inside the card's frame."""
    sw, cw = card.locator("body").evaluate(
        "b => [b.ownerDocument.documentElement.scrollWidth, b.ownerDocument.documentElement.clientWidth]"
    )
    assert sw <= cw, (sw, cw)


def _display_card(name: str, result: dict, ready: str, check) -> None:
    """Open one display-only card at 320px in both themes, wait for ``ready``, then ``check``;
    hostile names stay text (no element from them, no dialog), and an error result shows its message."""
    from playwright.sync_api import sync_playwright

    exe = _chromium_or_skip()
    with sync_playwright() as p:
        browser = _launch(p, exe)
        try:
            for theme in ("light", "dark"):
                page = browser.new_page(viewport={"width": 336, "height": 900})
                errors: list[str] = []
                dialogs: list[str] = []
                page.on("pageerror", lambda e, errors=errors: errors.append(str(e)))
                page.on("dialog", lambda d, dialogs=dialogs: (dialogs.append(d.message), d.dismiss()))
                _route(page)
                card = _open(page, name, result, width=320, theme=theme)
                card.locator(ready).first.wait_for(timeout=10_000)
                settled(page.frames[1])
                _fits(card)
                check(page, card)
                _fits(card)
                assert card.locator("img[src='x']").count() == 0 and not dialogs, dialogs
                _shot(page, f"{name}-{theme}-320")
                assert not errors, errors
                page.close()
            page = browser.new_page()
            card = _open(
                page,
                name,
                {"structuredContent": {"ok": False, "error": "not_found", "message": "gone " + HOSTILE}},
            )
            card.locator("#status.err").wait_for()
            assert ("gone " + HOSTILE) in card.locator("#status").inner_text().replace("\xa0", " ")
            assert card.locator("img[src='x']").count() == 0
        finally:
            browser.close()


def _keyboard_open(page, card, text: str) -> str:
    """Give a link the keyboard focus, press Enter, and return the URL the host was asked to open."""
    before = len(_calls(page, "ui/open-link"))
    target = card.locator("a.link", has_text=text).first
    assert target.get_attribute("href") is not None  # an anchor with an href is in the tab order
    target.focus()
    assert target.evaluate("a => a.ownerDocument.activeElement === a")
    target.press("Enter")
    page.wait_for_function(
        f"() => window.log.filter(m => m.method === 'ui/open-link').length > {before}", timeout=5_000
    )
    return _calls(page, "ui/open-link")[-1]["params"]["url"]


def test_compare_card_shows_each_side_and_the_differences_at_320px() -> None:
    def check(page, card) -> None:
        assert ("Deck A " + HOSTILE) in card.locator("#sides").inner_text().replace("\xa0", " ")
        assert card.locator("#count").inner_text().replace("\xa0", " ").lower() == "96 kept"
        rows = card.locator("#list .row")
        assert rows.count() == 1 and "Acidic Slime" in rows.first.inner_text().replace(
            "\xa0", " "
        )  # A only first
        # each tab counts its cards, as the summary does: "3 only in B" over 1 + 2 copies (item 12, T6)
        assert "3 only in B" in card.locator("#summary").inner_text().replace("\xa0", " ")
        assert (
            card.locator("#tabs button", has_text="In B only").locator(".n").inner_text().replace("\xa0", " ")
            == "(3)"
        )
        card.locator("#tabs button", has_text="In B only").click()
        assert card.locator("#list .row").count() == 2
        # (a no-break space may join a line's last two words: owner's pass-4 answer Q5)
        assert ("Arcane Signet " + HOSTILE) in card.locator("#list").inner_text().replace(
            "\xa0", " "
        ).replace("\xa0", " ")
        card.locator("#tabs button", has_text="In both").click()
        assert card.locator("#list .row").count() == 1  # Forest once, not twice
        assert "15 → 14" in card.locator("#list .row").first.inner_text().replace("\xa0", " ")
        delta = card.locator("#delta").inner_text().replace("\xa0", " ")
        assert "Lands" in delta and "−1" in delta and "+$3.50" in delta and "Tutors" not in delta

    _display_card("compare-card", {"structuredContent": COMPARE}, "#list .row", check)


def test_stats_card_shows_archidekts_estimate_only_when_no_bracket_is_set() -> None:
    """With no bracket set, the card names Archidekt's estimate from the cards with
    Archidekt's own notes (kept as text)."""
    stats = {
        **STATS["stats"],
        "archidekt_bracket": None,
        "bracket_estimate": {
            "bracket": 4,
            "kind": "estimate",
            "basis": ["two-card combo pieces: A, B"],
            "notes": ["If this is a late-game combo, your deck may be a Bracket: Upgraded " + HOSTILE],
        },
        "checks": {"problems": [], "ok": True, "legal": True},
    }

    def check(page, card) -> None:
        text = card.locator("#verdict").inner_text().replace("\xa0", " ")
        assert "Archidekt's estimate from cards: Optimized (4)." in text
        assert ("may be a Bracket: Upgraded " + HOSTILE) in text and "set on the deck" not in text

    _display_card("stats-card", {"structuredContent": {**STATS, "stats": stats}}, "#curve .col", check)


def test_stats_card_draws_curve_colours_price_and_verdict_at_320px() -> None:
    def check(page, card) -> None:
        assert card.locator("#title").inner_text().replace("\xa0", " ") == "Sample " + HOSTILE
        assert card.locator("#curve .col").count() == 8
        assert "15 at 3" in card.locator("#curve").get_attribute("aria-label")
        colours = card.locator("#colours li")
        assert colours.count() == 3 and "30 symbols" in colours.nth(1).inner_text().replace(
            "\xa0", " "
        )  # U, G, C
        facts = card.locator("#facts").inner_text().replace("\xa0", " ")
        assert "$412.50" in facts and "3.12" in facts
        verdict = card.locator("#verdict")
        # a bracket set on the deck is the deck's bracket; the estimate is not shown beside it
        assert "bad" in verdict.get_attribute(
            "class"
        ) and "Bracket: Core (2), set on the deck." in verdict.inner_text().replace("\xa0", " ")
        assert "Archidekt's estimate from cards" not in verdict.inner_text().replace("\xa0", " ")
        # the card glues a last word to its neighbour with a no-break space (no lone last word)
        assert ("Banned: " + HOSTILE) in verdict.inner_text().replace("\xa0", " ").replace("\xa0", " ")
        assert card.locator("#state").inner_text().replace("\xa0", " ").lower() == "2 problems"
        assert _keyboard_open(page, card, "Open in the app") == "https://mtg.test/decks/42"

    _display_card("stats-card", {"structuredContent": STATS}, "#curve .col", check)


def test_stats_card_says_unknown_for_a_deck_nobody_priced_and_keeps_a_part_sum() -> None:
    """A deck with no prices at all read "Price $0.00 (0 of 64 priced)" on the chat's stats card
    (audit P4): it says "unknown", muted and plain as the site does, at 4.5:1 in both themes. A
    partly priced deck keeps its sum and "(n of m priced)"."""
    from .test_card_search_filters_browser import CONTRAST

    def unpriced(page, card) -> None:
        facts = card.locator("#facts").inner_text().replace("\xa0", " ")
        assert "$0.00" not in facts and "0 of 64" not in facts, facts
        price = card.locator("#facts li", has_text="Price")
        assert price.count() == 1 and price.inner_text().replace("\xa0", " ").split() == [
            "Price",
            "unknown",
        ], facts
        got = price.locator("b").evaluate(
            "e => { const cs = getComputedStyle(e), ps = getComputedStyle(e.parentElement);"
            " return {weight: cs.fontWeight, size: parseFloat(cs.fontSize), around: parseFloat(ps.fontSize),"
            " color: cs.color, muted: getComputedStyle(e.parentElement.firstElementChild).color}; }"
        )
        assert got["weight"] == "400" and got["size"] <= got["around"] + 0.01, got
        assert got["color"] == got["muted"], got  # the label's muted grey, not the value's black
        assert page.frames[1].evaluate(CONTRAST, "#facts li b") == []

    none = {**STATS["stats"], "price_total": 0.0, "priced_cards": 0}
    _display_card("stats-card", {"structuredContent": {**STATS, "stats": none}}, "#curve .col", unpriced)

    def part(page, card) -> None:
        price = card.locator("#facts li", has_text="Price")
        words = price.inner_text().replace("\xa0", " ").split()
        assert words == ["Price", "$412.50", "(48", "of", "64", "priced)"], words
        assert price.locator("b").evaluate("e => getComputedStyle(e).fontWeight") != "400"

    some = {**STATS["stats"], "priced_cards": 48}
    _display_card("stats-card", {"structuredContent": {**STATS, "stats": some}}, "#curve .col", part)


def test_deck_list_card_lists_decks_with_covers_and_links_at_320px() -> None:
    def check(page, card) -> None:
        rows = card.locator("#list .row.deck")
        assert rows.count() == 2 and card.locator("#title").inner_text().replace("\xa0", " ") == "Your decks"
        assert ("Sample " + HOSTILE) in rows.first.inner_text().replace("\xa0", " ").replace("\xa0", " ")
        assert "private" in rows.first.inner_text().replace(
            "\xa0", " "
        ) and "commander" in rows.first.inner_text().replace("\xa0", " ")
        cover = rows.first.locator("img.cover")
        assert cover.count() == 1 and "art_crop" in cover.get_attribute("src")
        assert cover.get_attribute("src").startswith("https://api.scryfall.com/")
        assert rows.nth(1).locator("img").count() == 0
        assert _keyboard_open(page, card, "Open in the app") == "https://mtg.test/decks/42"
        # one link a deck: the page here (it has the Archidekt link), not Archidekt as a second
        # pill under every deck (re-audit D26)
        assert rows.first.locator(".links a").count() == 1
        assert card.locator("a.link", has_text="Archidekt").count() == 0

    _display_card("deck-list-card", {"structuredContent": MY_DECKS}, "#list .row.deck", check)

    def check_search(page, card) -> None:
        assert card.locator("#title").inner_text().replace("\xa0", " ") == "Decks found"
        assert ("by amy " + HOSTILE) in card.locator("#list").inner_text().replace("\xa0", " ")
        assert "more" in card.locator("#note").inner_text().replace("\xa0", " ")
        assert _keyboard_open(page, card, "Open in the app") == "https://mtg.test/decks/7"

    _display_card("deck-list-card", {"structuredContent": SEARCH}, "#list .row.deck", check_search)


def test_scan_card_flags_unrecognised_items_and_links_the_scan_page_at_320px() -> None:
    def check(page, card) -> None:
        assert card.locator("#title").inner_text().replace("\xa0", " ") == "Binder " + HOSTILE
        rows = card.locator("#list .row")
        assert rows.count() == 3
        assert "flag" in rows.first.get_attribute("class")  # the unrecognised item comes first
        assert ("Zzyzx " + HOSTILE) in rows.first.inner_text().replace("\xa0", " ")
        assert "not recognized" in rows.first.inner_text().replace("\xa0", " ")
        assert "read as Islnad" in card.locator("#list").inner_text().replace("\xa0", " ")
        assert (
            card.locator("#summary").inner_text().replace("\xa0", " ")
            == "3 cards recognized, 1 item needs a look."
        )
        assert _keyboard_open(page, card, "Open the Scan page") == "https://mtg.test/scan"

    _display_card("scan-card", {"structuredContent": SCAN}, "#list .row", check)


# WCAG contrast of each mana-curve label against what is drawn behind it (the nearest painted box)
CURVE_LABELS = """() => {
  function rgb(s) { const m = s.match(/[\\d.]+/g); return m ? m.map(Number) : [0, 0, 0, 0]; }
  function lum(c) {
    const a = c.slice(0, 3).map(v => {
      v /= 255;
      return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * a[0] + 0.7152 * a[1] + 0.0722 * a[2];
  }
  function bg(e) {
    for (; e; e = e.parentElement) {
      const c = rgb(getComputedStyle(e).backgroundColor);
      if (c.length < 4 || c[3] > 0) return c;
    }
    return [255, 255, 255];
  }
  return [...document.querySelectorAll(".curve i")].map(i => {
    const a = lum(rgb(getComputedStyle(i).color)), z = lum(bg(i));
    return [i.textContent, (Math.max(a, z) + 0.05) / (Math.min(a, z) + 0.05)];
  });
}"""


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_deck_card_curve_labels_read_against_their_background(theme: str) -> None:
    """The mana curve's labels (0 to 7+) sit on the card, not inside their bars: each one
    reaches 4.5:1 against what is behind it (a "0" under an empty bar measured 1.1:1 against the
    bar it belonged to). The bars keep their heights, one per mana value."""
    from playwright.sync_api import sync_playwright

    exe = _chromium_or_skip()
    with sync_playwright() as p:
        browser = _launch(p, exe)
        try:
            for width in (344, 390, 673, 1280):
                page = browser.new_page(viewport={"width": width, "height": 900})
                _route(page, deck=DECK)
                card = _open(
                    page,
                    "deck-card",
                    {"structuredContent": {"ok": True}, "_meta": {"mtg/card": {"deck": DECK}}},
                    width=width - 24,
                    theme=theme,
                )
                card.locator(".curve i").nth(7).wait_for()
                labels = page.frames[1].evaluate(CURVE_LABELS)
                assert [t for t, _ in labels] == ["0", "1", "2", "3", "4", "5", "6", "7+"]
                assert all(r >= 4.5 for _, r in labels), (width, labels)
                heights = page.frames[1].evaluate(
                    "() => [...document.querySelectorAll('.curve b')].map(b => b.offsetHeight)"
                )
                assert heights == [2, 28, 2, 28, 2, 2, 28, 2], heights  # curve 1, 3 and 6: one card each
                from .test_cards_audit_browser import _frame_follows

                _frame_follows(page)  # the frame takes the card's height (size-changed)
                _shot(page, f"l14-deckcard-curve-{width}-{theme}")
                page.close()
        finally:
            browser.close()


AS_OF = "2026-11-03T22:00:00+00:00"  # late on 3 Nov in UTC: already 4 Nov east of UTC+2
FAR_EAST = "Pacific/Kiritimati"  # UTC+14: the day after, so the page must name the UTC day
# the gateway's own line when the day can't be read: no "and prices" (audit A2)
AS_OF_NOTE = as_of_line("soon")


def test_printings_card_says_when_the_list_came_from_the_gateways_copy() -> None:
    """While Scryfall isn't answering, card_printings answers from the gateway's daily copy
    (``from_local_copy`` and ``as_of`` on the tool result, and on the link's JSON): the card says so
    over the list, with the copy's day in the viewer's locale, or the gateway's own line when the
    day can't be read; a live list shows nothing there (audit N15)."""
    from playwright.sync_api import sync_playwright

    exe = _chromium_or_skip()
    summary = {"ok": True, "oracle_id": "o-1", "name": "Sol Ring", "total_cards": 3, "has_more": False}
    meta = {"_meta": {"mtg/card": {"link": LINK, "name": "Sol Ring", "oracle_id": "o-1", "total": 3}}}
    with sync_playwright() as p:
        browser = _launch(p, exe)
        try:
            page = browser.new_page(timezone_id=FAR_EAST)
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            # the tool result says it: the day, formatted on the card
            _route(page, printings=PRINTINGS)
            copy = {**summary, "from_local_copy": True, "as_of": AS_OF}
            card = _open(page, "printings-card", {"structuredContent": copy, **meta})
            card.locator(".tile").nth(2).wait_for()
            # the UTC day, as the tools say it (audit 43b8 low): never the viewer's own day
            day = page.evaluate(
                "iso => new Intl.DateTimeFormat(undefined, {dateStyle: 'medium', timeZone: 'UTC'})"
                ".format(new Date(iso))",
                AS_OF,
            )
            local = page.evaluate(
                "iso => new Intl.DateTimeFormat(undefined, {dateStyle: 'medium'}).format(new Date(iso))",
                AS_OF,
            )
            assert local != day  # the browser sits a day ahead of UTC here
            note = card.locator("#asof")
            assert note.is_visible() and note.get_attribute("role") == "status"
            # the picker's short line, word for word (audit P8); the card never says "and prices"
            said = f"As of {day} \u00b7 Scryfall can't be reached right now"
            assert note.inner_text().replace("\xa0", " ").strip() == said
            assert note.bounding_box()["y"] < card.locator("#grid").bounding_box()["y"]  # over the list
            # the day can't be read: the gateway's own line, from the link's JSON
            page.unroute("https://mtg.test/cards/data/*")
            unread = {**PRINTINGS, "from_local_copy": True, "as_of": "soon", "as_of_note": AS_OF_NOTE}
            _route(page, printings=unread)
            card = _open(page, "printings-card", {"structuredContent": summary, **meta})
            card.locator(".tile").nth(2).wait_for()
            assert card.locator("#asof").inner_text().replace("\xa0", " ").strip() == AS_OF_NOTE
            assert AS_OF_NOTE == "From the gateway's own copy \u00b7 Scryfall can't be reached right now"
            # a live list: nothing there
            page.unroute("https://mtg.test/cards/data/*")
            _route(page, printings=PRINTINGS)
            card = _open(page, "printings-card", {"structuredContent": summary, **meta})
            card.locator(".tile").nth(2).wait_for()
            assert not card.locator("#asof").is_visible()
            assert errors == [], errors
        finally:
            browser.close()


def test_stats_card_treats_a_missing_or_unreadable_total_as_unknown() -> None:
    """Audit A4: ``price_total`` 0 with no ``priced_cards`` (an older payload) and a missing or
    non-numeric total with cards priced read "$0.00 …"; both are a price nobody knows. A real total
    without a priced count, or a true 0 with cards priced, is still shown."""
    from playwright.sync_api import sync_playwright

    exe = _chromium_or_skip()
    base = {k: v for k, v in STATS["stats"].items() if k not in ("price_total", "priced_cards")}
    cases = [
        ({"price_total": 0}, "Price unknown"),
        ({"price_total": 0.0, "priced_cards": 0}, "Price unknown"),
        ({"price_total": None, "priced_cards": 48}, "Price unknown"),
        ({"price_total": "n/a", "priced_cards": 48}, "Price unknown"),
        ({"price_total": 412.5}, "Price $412.50"),
        ({"price_total": 0, "priced_cards": 48}, "Price $0.00 (48 of 64 priced)"),
        # only a finite number or a string that is wholly a number counts (audit 43b8 low)
        ({"price_total": True, "priced_cards": 48}, "Price unknown"),
        ({"price_total": [5], "priced_cards": 48}, "Price unknown"),
        ({"price_total": "12abc", "priced_cards": 48}, "Price unknown"),
        ({"price_total": "0", "priced_cards": 48}, "Price $0.00 (48 of 64 priced)"),
        ({"price_total": "412.5", "priced_cards": 48}, "Price $412.50 (48 of 64 priced)"),
    ]
    with sync_playwright() as p:
        browser = _launch(p, exe)
        try:
            page = browser.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            _route(page)
            for extra, said in cases:
                card = _open(page, "stats-card", {"structuredContent": {**STATS, "stats": {**base, **extra}}})
                card.locator("#curve .col").first.wait_for(timeout=10_000)
                price = card.locator("#facts li", has_text="Price")
                assert " ".join(price.inner_text().replace("\xa0", " ").split()) == said, (
                    extra,
                    price.inner_text().replace("\xa0", " "),
                )
                plain = price.locator("b").evaluate("e => getComputedStyle(e).fontWeight") == "400"
                assert plain == (said == "Price unknown"), (extra, said)
            assert errors == [], errors
        finally:
            browser.close()
