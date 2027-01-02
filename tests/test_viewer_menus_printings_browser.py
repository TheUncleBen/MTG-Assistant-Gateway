from __future__ import annotations

import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from .test_printing_picker_browser import PNG, Server
from .test_scan_browser import _chromium_path
from .ui_matrix import GROW_MARK, TEXT_SCALE
from .waits import expect, open_page, poll, redrawn, settled

pytest.importorskip("playwright")

STATIC = Path(__file__).resolve().parent.parent / "src/mtg_gateway/static"
TEXT = re.compile(r".*/cards/api/text\?.*")
RULINGS = re.compile(r".*/cards/api/rulings\?.*")
HISTORY = re.compile(r".*/watchlist/api/card\?.*")
PRINTS = re.compile(r".*/scan/api/(prints|printing|peek)\?.*")
NO_TEXT = "No rules text available for this card."
FACES = {"text": "{T}: Add {C}{C}.", "type": "Artifact"}


def commander_row(server: Server) -> dict:
    return next(c for c in server.ark.decks[42]["cards"] if c["categories"] == ["Commander"])


@pytest.fixture(scope="module")
def site(tmp_path_factory) -> Iterator[tuple[Server, str]]:
    s = Server(tmp_path_factory.mktemp("viewer_menus"))
    row = commander_row(s)
    row["modifier"] = "Foil"
    row["card"]["prices"] = {"tcg": 19.99}
    s.start()
    try:
        yield s, s.sign_in_and_link()
    finally:
        s.stop()


@pytest.fixture(scope="module")
def browser() -> Iterator:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        try:
            yield b
        finally:
            b.close()


@contextmanager
def at(browser, site, path: str, width: int = 1280, height: int = 800, **kw) -> Iterator:
    server, sid = site
    ctx = browser.new_context(
        viewport={"width": width, "height": height}, service_workers="block", locale="en-US", **kw
    )
    ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
    ctx.route(
        re.compile(r"https://cards\.scryfall\.io/.*"),
        lambda r: r.fulfill(status=200, content_type="image/png", body=PNG),
    )
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    try:
        open_page(page, server.base + path)
        yield page
        assert errors == []
    finally:
        ctx.close()


def grow(page) -> None:
    page.evaluate(GROW_MARK)
    page.evaluate(TEXT_SCALE, 2)
    redrawn(page)


def show(page, card: dict) -> None:
    page.evaluate(
        "c => { window.MtgCardView.close(); window.MtgCardView.open(c, []); }", {"links": {}, **card}
    )
    page.locator(".cardview.open").wait_for()
    settled(page)


def refuse(status: int, kind: str, message: str) -> dict:
    return {
        "status": status,
        "content_type": "application/json",
        "body": json.dumps({"ok": False, "error": kind, "message": message}),
    }


def answers(page, pattern, *replies: dict) -> list[str]:
    asked: list[str] = []

    def reply(route) -> None:
        asked.append(route.request.url)
        route.fulfill(**replies[min(len(asked), len(replies)) - 1])

    page.route(pattern, reply)
    return asked


@pytest.mark.parametrize(
    "bad,said",
    [
        (
            refuse(503, "unavailable", "Scryfall is resting."),
            "The card text could not be read: Scryfall is resting. Open the card again to retry.",
        ),
        (
            refuse(429, "busy", "Too many lookups at once."),
            "The card text could not be read: Too many lookups at once. Open the card again to retry.",
        ),
        (
            refuse(404, "not_found", "Scryfall knows no such card."),
            "The card text could not be read: Scryfall knows no such card.",
        ),
        (
            {"status": 502, "content_type": "text/html", "body": "<h1>Bad gateway</h1>"},
            "The card text could not be read: the gateway did not answer. Open the card again to retry.",
        ),
    ],
    ids=["503", "429", "404", "no-json"],
)
def test_a_failed_read_is_named_and_the_next_opening_asks_again(browser, site, bad: dict, said: str) -> None:
    with at(browser, site, "/decks/42") as page:
        asked = answers(page, TEXT, bad, {"json": {"ok": True, "card": {"name": "Sol Ring", **FACES}}})
        read = (
            "() => { window.MtgCardView.close();"
            " window.MtgCardView.openRead({name: 'Sol Ring', links: {}}, []); }"
        )
        page.evaluate(read)
        text = page.locator(".cardview.open .cardtext")
        expect(text).to_have_text(said)
        assert NO_TEXT not in text.inner_text()
        page.evaluate(read)
        expect(text.locator(".type")).to_have_text("Artifact")
        assert len(asked) == 2


def test_a_card_that_was_read_and_has_no_text_keeps_its_sentence(browser, site) -> None:
    with at(browser, site, "/decks/42") as page:
        answers(page, TEXT, {"json": {"ok": True, "card": {"name": "Bear", "text": "", "faces": []}}})
        page.evaluate("() => { window.MtgCardView.openRead({name: 'Bear', links: {}}, []); }")
        expect(page.locator(".cardview.open .cardtext")).to_have_text(NO_TEXT)


def test_a_late_answer_never_replaces_another_card(browser, site) -> None:
    with at(browser, site, "/decks/42") as page:
        held: list = []
        page.route(TEXT, lambda r: held.append(r))
        page.evaluate("() => { window.MtgCardView.openRead({name: 'Slow Card', links: {}}, []); }")
        poll(page, lambda: len(held) == 1)
        show(page, {"name": "Second Card", "text": "Draw a card."})
        held[0].fulfill(json={"ok": True, "card": {"name": "Slow Card", **FACES}})
        settled(page)
        expect(page.locator("#cardview-title")).to_have_text("Second Card")


def history(page, card: dict):
    page.route(TEXT, lambda r: r.fulfill(json={"ok": True, "card": {"name": card["name"], **FACES}}))
    show(page, card)
    page.locator(".cardview .cv-disc", has_text="Price history").click()
    return page.locator("#cardview-prices")


OWNED = {"where": ["decks"], "finish": "nonfoil", "currency": "usd", "price": None, "history": []}
WATCH = {"watch_id": "w1", "set": "cmr", "collector_number": "393", "finish": "nonfoil", "currency": "usd"}
IMG = "https://cards.scryfall.io/normal/front/0/f/x.jpg"
PRICED = {"name": "Priced", "set": "CMR 393", "finish": "Normal", "price": "3.99"}


@pytest.mark.parametrize(
    "answer",
    [
        {"ok": True, "watches": [], "owned": OWNED},
        {"ok": True, "watches": [{**WATCH, "price": None, "history": []}], "owned": None},
        {"ok": True, "watches": [{**WATCH, "price": 3.99, "history": []}], "owned": None},
    ],
    ids=["in-a-deck", "watched-not-read-yet", "watched"],
)
def test_a_card_with_a_price_is_not_called_unpriced(browser, site, answer: dict) -> None:
    with at(browser, site, "/decks/42") as page:
        answers(page, HISTORY, {"json": answer})
        box = history(page, PRICED)
        expect(box).to_contain_text("No price history yet. It starts with the next daily check")
        seen = page.locator(".cardview.open").inner_text()
        assert "Not priced yet" not in seen and "$3.99" in seen


def test_a_card_without_a_price_is_still_called_unpriced(browser, site) -> None:
    with at(browser, site, "/decks/42") as page:
        answers(page, HISTORY, {"json": {"ok": True, "watches": [], "owned": OWNED}})
        box = history(page, {**PRICED, "price": ""})
        expect(box).to_contain_text("Not priced yet. The price comes with the next daily check")


def test_one_press_after_the_error_reads_the_prices_again(browser, site) -> None:
    with at(browser, site, "/decks/42") as page:
        good = {"ok": True, "watches": [], "owned": None}
        asked = answers(page, HISTORY, refuse(503, "busy", "Come back later."), {"json": good})
        box = history(page, PRICED)
        expect(box.locator(".notice.error")).to_have_text(
            "The price history could not be read: Come back later.Try again"
        )
        box.locator("button", has_text="Try again").click()
        expect(box).to_contain_text("This card is not on your watchlist")
        opener = page.locator(".cardview .cv-disc", has_text="Price history")
        assert opener.evaluate("b => b === document.activeElement")
        assert len(asked) == 2


@pytest.mark.parametrize(
    "bad,said",
    [
        (
            refuse(503, "unavailable", "Scryfall is resting."),
            "The rulings could not be read: Scryfall is resting.Try again",
        ),
        (
            refuse(404, "not_found", "No card found with the given ID."),
            "Scryfall has no rulings page for this card.",
        ),
    ],
    ids=["503", "404"],
)
def test_a_rulings_error_has_one_full_stop_and_only_useful_advice(
    browser, site, bad: dict, said: str
) -> None:
    with at(browser, site, "/decks/42") as page:
        answers(page, RULINGS, bad)
        show(page, {"name": "Sol Ring"})
        page.locator(".cardview .cv-disc", has_text="Rulings").click()
        expect(page.locator("#cardview-rulings")).to_have_text(said)
        again = page.locator("#cardview-rulings button", has_text="Try again")
        if again.count():
            page.unroute(RULINGS)
            answers(page, RULINGS, {"json": {"ok": True, "rulings": []}})
            again.click()
            expect(page.locator("#cardview-rulings")).to_contain_text("No official rulings")


DAYS = [{"day": "2025-12-26", "price": 3.0}, {"day": "2025-12-27", "price": 4.0}]
DRAWN = """e => { const c = getComputedStyle(e, e.matches('.chev') ? null : '::after');
  return [c.width, c.height, c.borderRightWidth, c.borderBottomWidth, c.borderRightColor]; }"""


def test_the_controls_of_price_history_stand_right_and_its_table_is_the_shared_fold(browser, site) -> None:
    with at(browser, site, "/decks/42") as page:
        watch = {**WATCH, "price": 4.0, "history": DAYS}
        answers(
            page,
            HISTORY,
            {"json": {"ok": True, "watches": [], "owned": {**OWNED, "price": 4.0, "history": DAYS}}},
            {"json": {"ok": True, "watches": [watch], "owned": None}},
        )
        box = history(page, PRICED)
        expect(box.locator("summary.fold-btn")).to_have_text("Price history table")
        for name in ("Watch this card", "Open the watchlist"):
            if name != "Watch this card":
                box = history(page, PRICED)
            btn = box.locator(".ui-actions.end .btn", has_text=name)
            btn.wait_for()
            b, row = btn.bounding_box(), box.locator(".ui-actions").bounding_box()
            assert abs(b["x"] + b["width"] - row["x"] - row["width"]) <= 1


@pytest.mark.parametrize("scale", [1, 2])
def test_a_day_in_price_history_stays_on_one_line(browser, site, scale: int) -> None:
    with at(browser, site, "/decks/42", 360, 780, has_touch=True, is_mobile=True) as page:
        dear = [{**d, "price": 1238.5} for d in DAYS]
        watch = {**WATCH, "price": 1238.5, "history": dear}
        answers(page, HISTORY, {"json": {"ok": True, "watches": [watch], "owned": None}})
        box = history(page, PRICED)
        day = box.locator("tr th[scope=row]").first
        expect(day).to_have_text("Dec\u00a027,\u00a02025")
        if scale == 2:
            grow(page)
        assert (
            day.evaluate(
                "e => { const r = document.createRange(); r.selectNodeContents(e);"
                " return new Set([...r.getClientRects()].map(q => Math.round(q.top))).size; }"
            )
            == 1
        )
        assert (
            page.evaluate(
                "() => { const t = document.querySelector('#cardview-prices');"
                " const edge = t.getBoundingClientRect().right -"
                " parseFloat(getComputedStyle(t).paddingRight); return Math.max("
                "...[...t.querySelectorAll('td')].map(e => { const r = document.createRange();"
                " r.selectNodeContents(e);"
                " return r.getBoundingClientRect().right - edge; })); }"
            )
            <= 0
        )


@pytest.mark.parametrize("scale", [1, 2])
def test_the_viewers_arrows_are_one_kind(browser, site, scale: int) -> None:
    with at(browser, site, "/cards?q=Sol%20Ring") as page:
        show(page, PRICED)
        if scale == 2:
            grow(page)
        arrows = page.locator(".cardview .printrow .chev, .cardview .cv-disc")
        looks = [arrows.nth(i).evaluate(DRAWN) for i in range(arrows.count())]
        assert len(looks) == 3 and looks[0] == looks[1] == looks[2], looks
        assert page.locator(".cardview .printrow .chev").inner_text() == ""


@pytest.mark.parametrize("width", [360, 600, 673, 720, 1280])
def test_the_card_text_starts_where_the_note_of_the_test_starts(browser, site, width: int) -> None:
    with at(browser, site, "/decks/42", width) as page:
        show(
            page,
            {"name": "Bear", "img": "https://cards.scryfall.io/small/front/0/0/x.jpg", "ctx": "Not played"},
        )
        note, text = (page.locator(f".cardview .{c}").bounding_box() for c in ("cv-ctx", "cardtext"))
        assert abs(note["x"] - text["x"]) <= 1 and note["y"] + note["height"] <= text["y"], (note, text)


def test_the_card_models_link_stands_at_the_right_of_its_notice(browser, site) -> None:
    with at(browser, site, "/decks/42") as page:
        show(page, {"name": "Bear", "ctx": "Not played", "model": "/history/models?x=1"})
        box = page.locator(".cardview .cv-ctx").bounding_box()
        btn = page.locator(".cardview .cv-ctx .ui-actions .btn").bounding_box()
        assert box["x"] + box["width"] - btn["x"] - btn["width"] <= 16


def test_an_opened_rows_arrow_points_down_from_the_rows_middle(browser, site) -> None:
    with at(browser, site, "/decks/42", reduced_motion="reduce") as page:
        answers(page, RULINGS, {"json": {"ok": True, "rulings": []}})
        show(page, {"name": "Sol Ring"})
        row = page.locator(".cardview .cv-disc", has_text="Rulings")
        row.click()
        expect(row).to_have_attribute("aria-expanded", "true")
        shift = row.evaluate(
            """e => { const c = getComputedStyle(e, '::after'), h = parseFloat(c.height);
              const m = new DOMMatrix(c.transform);
              return [m.f + h * Math.SQRT1_2 / 2, Math.round(Math.atan2(m.b, m.a) * 180 / Math.PI)]; }"""
        )
        assert shift[1] == 45 and abs(shift[0]) <= 1, shift


def test_a_printing_does_not_break_after_its_set_code(browser, site) -> None:
    with at(browser, site, "/decks/42") as page:
        show(page, {"name": "Priced", "set": "CMR 427", "custom": True})
        assert "CMR\u00a0#427" in page.locator(".cardview .facts").evaluate("e => e.textContent")


def picker(page, extra: str = "") -> None:
    page.evaluate(
        "() => { MtgPrintPick.open({name: 'Sol Ring', current: {set: 'cmr', number: '472'},"
        f" onPick: () => {{}}{extra}}}); }}"
    )
    page.locator(".printpick.open").wait_for()


def test_the_deck_is_named_only_where_a_deck_asks(browser, site) -> None:
    with at(browser, site, "/decks/42") as page:
        for extra, tag, button in (
            (", deck: true", "In the deck now", "Already in the deck"),
            ("", "Shown now", "Already this printing"),
        ):
            picker(page, extra)
            current = page.locator(".printpick .pptile.current")
            current.click()
            expect(page.locator(".pppreview .ppmine")).to_have_text(tag)
            expect(page.locator(".pppreview .ppuse")).to_have_text(button)
            page.keyboard.press("Escape")


def test_the_card_searchs_printings_never_speak_of_a_deck(browser, site) -> None:
    with at(browser, site, "/cards?q=Sol%20Ring") as page:
        show(page, {"name": "Sol Ring", "set": "CMR 472", "finish": "Normal"})
        page.locator(".cardview .printrow").click()
        page.locator(".printpick .pptile.current").click()
        expect(page.locator(".pppreview .ppmine")).to_have_text("Shown now")


@pytest.mark.parametrize(
    "width,scale,hint", [(1280, 1, "Filter by set name or code"), (360, 2, "Set or code")]
)
def test_the_filter_in_printings_is_the_shared_search_field(browser, site, width, scale, hint) -> None:
    with at(browser, site, "/decks/42", width) as page:
        picker(page)
        page.locator(".printpick .pptile").first.wait_for()
        if scale == 2:
            grow(page)
        field = page.locator(".printpick .ui-search > #pp-q")
        expect(field).to_have_attribute("placeholder", hint)
        assert page.locator(".printpick .ui-search > svg.i circle").count() == 1


def test_a_printings_date_is_written_as_elsewhere(browser, site) -> None:
    with at(browser, site, "/decks/42") as page:
        picker(page)
        page.locator(".printpick .pptile", has_text="CMR #472").click()
        line = page.locator(".pppreview .ppline").evaluate("e => e.textContent").replace("\u00a0", " ")
        assert line == "CMR #472 · Released Nov 20, 2020"


def test_printings_that_fail_leave_no_empty_pane(browser, site) -> None:
    with at(browser, site, "/decks/42") as page:
        page.route(PRINTS, lambda r: r.fulfill(**refuse(503, "unavailable", "Scryfall is resting.")))
        picker(page)
        retry = page.locator(".printpick .ppstatus.error button", has_text="Try again")
        retry.wait_for()
        assert not page.locator(".printpick .ppmain").is_visible()
        page.unroute(PRINTS)
        retry.click()
        expect(page.locator(".printpick .pptile").first).to_be_visible()
        expect(page.locator(".pppreview")).to_be_visible()


@pytest.mark.parametrize("top", [80, 400, 700])
def test_a_menu_on_a_phone_uses_its_whole_height_wherever_its_button_is(browser, site, top: int) -> None:
    with at(browser, site, "/decks/42", 360, 780, has_touch=True, is_mobile=True) as page:
        page.evaluate(
            """(top) => { const b = document.createElement('button'); b.id = 'low';
              b.style.cssText = `position:fixed;left:10px;top:${top}px`; document.body.append(b);
              const M = MtgMenu; M.open({head: 'Deck', anchor: b,
                items: Array.from({length: 40}, (_, i) => M.item('Row ' + i, 'eye'))}, 10, top); }""",
            top,
        )
        box = page.locator(".ctxmenu").bounding_box()
        assert -1 <= 780 * 0.85 - box["height"] < 44 and abs(box["y"] + box["height"] - 780) <= 1, box
        rows = page.locator(".ctxmenu [role=menuitem]")
        rows.last.scroll_into_view_if_needed()
        assert rows.last.bounding_box()["y"] + rows.last.bounding_box()["height"] <= 780


def test_every_menu_icon_is_drawn() -> None:
    drawn = re.search(r"var PATHS = \{(.*?)\n  \};", (STATIC / "cardmenu.js").read_text(), re.S).group(1)
    have = set(re.findall(r"^\s+\"?([a-z-]+)\"?: \"", drawn, re.M))
    used = set()
    for f in STATIC.glob("*.js"):
        text = f.read_text()
        used |= set(re.findall(r"Menu\.icon\(\"([a-z-]+)\"\)", text))
        for second in re.findall(
            r"\b(?:item|link)\((?:\"[^\"\n]*\"[^,\n]*|[^,\"()\n]+[^,\n]*), ([^,\n]+)", text
        ):
            used |= set(re.findall(r"\"([a-z-]+)\"", second))
    assert {"activity", "user", "list"} <= used and used <= have, sorted(used - have)


@pytest.mark.parametrize(
    "call,path,unknown",
    [
        ("collect", "/collection/api/add", "It is not known whether “Sol Ring” was added to your binder."),
        ("pin", "/lists/pins", "It is not known whether “Sol Ring” was pinned."),
    ],
)
def test_a_failed_menu_action_says_what_failed(browser, site, call: str, path: str, unknown: str) -> None:
    with at(browser, site, "/decks/42") as page:
        page.route(f"**{path}", lambda r: r.fulfill(status=502, content_type="text/html", body="<p>no</p>"))
        page.evaluate(f"() => {{ MtgMenu.{call}('Sol Ring'); }}")
        msg = page.locator(".cards-toast.error .msg")
        msg.wait_for()
        assert msg.inner_text().replace("\u00a0", " ") == unknown
        page.unroute(f"**{path}")
        page.route(
            f"**{path}", lambda r: r.fulfill(json={"ok": False, "message": "The day's limit is reached."})
        )
        page.evaluate(f"() => {{ MtgMenu.{call}('Sol Ring'); }}")
        expect(msg).to_contain_text("“Sol Ring” could not be ")
        expect(msg).to_contain_text(": The day's limit is reached.")


def commander(page):
    return page.locator("#gf-command .gf-card").first


def test_the_goldfish_viewer_knows_as_much_as_the_deck_page(browser, site) -> None:
    name = commander_row(site[0])["card"]["oracleCard"]["name"]
    seen = []
    for path, where in (("/decks/42", ".deckview"), ("/decks/42/goldfish", "#gf-command")):
        with at(browser, site, path) as page:
            page.locator(f'{where} [data-card="{name}"]').first.click()
            row = page.locator(".cardview.open .printrow .val, .cardview.open .facts dd")
            row.first.wait_for()
            seen.append(" · ".join(row.all_text_contents()).replace("\u00a0", " "))
    for shown in seen:
        assert "Mythic · Foil" in shown and "$19.99" in shown, seen


def test_goldfishs_card_menu_offers_the_watch_in_the_cards_finish(browser, site) -> None:
    with at(browser, site, "/decks/42/goldfish") as page:
        sent: list[dict] = []

        def watch(route) -> None:
            sent.append(json.loads(route.request.post_data))
            route.fulfill(json={"ok": True, "watch": {"watch_id": "w", "name": "x", "created": True}})

        page.route("**/watchlist/api/watch", watch)
        page.locator("#gf-command .gf-c .kebab").first.click()
        page.locator(".ctxmenu [role=menuitem]", has_text="Watch this card").click()
        poll(page, lambda: len(sent) == 1)
        assert sent[0]["finish"] == "foil"


@pytest.mark.parametrize("width", [600, 720, 1280])
def test_the_words_of_an_empty_zone_start_at_its_heading(browser, site, width: int) -> None:
    with at(browser, site, "/decks/42/goldfish", width) as page:
        off = page.evaluate(
            """() => ['battlefield', 'graveyard', 'exile'].map(z => {
              const s = document.querySelector('#gf-' + z), left = e => { const r = document.createRange();
                r.selectNodeContents(e); return r.getClientRects()[0].left; };
              return Math.abs(left(s.querySelector('.gf-empty .t')) - left(s.querySelector('h2'))); })"""
        )
        assert max(off) <= 2, off


@pytest.mark.parametrize(
    "width,height,scale,tall",
    [
        (984, 1016, 1, False),
        (1280, 800, 1, False),
        (1920, 1080, 1, False),
        (1280, 800, 2, False),
        (360, 780, 2, False),
        (360, 480, 2, True),
    ],
)
def test_the_buttons_for_a_printing_are_in_sight_when_its_pane_opens(
    browser, site, width: int, height: int, scale: int, tall: bool
) -> None:
    with at(browser, site, "/decks/42", width, height) as page:
        picker(page, ", deck: true, onWatch: () => Promise.resolve()")
        page.locator(".pptile").first.wait_for()
        if width == 360:
            page.locator(".pptile").nth(1).click()
        if scale == 2:
            grow(page)
        settled(page)
        pane = page.locator(".pppreview").bounding_box()
        acts = page.locator(".pppreview .ppacts")
        share = acts.bounding_box()["height"] / pane["height"]
        assert (share > (0.6 if width >= 900 else 0.5)) is tall, share
        assert acts.evaluate("e => getComputedStyle(e).position") == ("static" if tall else "sticky")
        if tall:
            return
        for cls in ("ppuse", "ppwatch"):
            b = page.locator(f".pppreview .{cls}").bounding_box()
            edge = page.locator(".printpick .ppbox").bounding_box()
            low = min(pane["y"] + pane["height"], edge["y"] + edge["height"])
            assert b["y"] >= pane["y"] and b["y"] + b["height"] <= low, (cls, b, pane)
        if height == 780:
            ends = [
                b["y"] + b["height"]
                for b in (e.bounding_box() for e in acts.locator("button, a").all() if e.is_visible())
            ]
            assert low - max(ends) <= 5, (low, ends)


def test_the_binders_viewer_reads_a_text_the_page_did_not_have(browser, site) -> None:
    with at(browser, site, "/decks/42") as page:
        asked = answers(
            page,
            TEXT,
            refuse(503, "unavailable", "Scryfall is resting."),
            {"json": {"ok": True, "card": {"name": "Sol Ring", **FACES}}},
        )
        text = page.locator(".cardview.open .cardtext")
        show(page, {"name": "Sol Ring"})
        expect(text).to_contain_text("The card text could not be read: Scryfall is resting.")
        show(page, {"name": "Sol Ring"})
        expect(text.locator(".type")).to_have_text("Artifact")
        show(page, {"name": "Sol Ring", "text": "Known."})
        assert len(asked) == 2


def test_a_text_read_late_leaves_the_printing_and_the_reader_where_they_are(browser, site) -> None:
    late = {"text": "Late.", "price": "0.07", "artist": "Other", "flavor": "Other words", "rank": "5"}
    with at(browser, site, "/decks/42") as page:
        held: list = []
        page.route(TEXT, lambda r: held.append(r))
        answers(page, RULINGS, {"json": {"ok": True, "rulings": [{"date": "2020-01-01", "text": "Ruled."}]}})
        show(
            page,
            {"name": "Vanilla", "set": "LEA 1", "finish": "Foil", "price": "19.99", "artist": "Mine"},
        )
        rulings = page.locator(".cardview .cv-disc", has_text="Rulings")
        rulings.click()
        page.locator(".cardview .rulings li").wait_for()
        held[0].fulfill(json={"ok": True, "card": {"name": "Vanilla", **late}})
        view = page.locator(".cardview.open")
        expect(view.locator(".cardtext")).to_contain_text("Late.")
        said = view.inner_text()
        assert "$19.99" in said and "Mine" in said and "Other" not in said and "0.07" not in said, said
        assert rulings.get_attribute("aria-expanded") == "true"
        expect(view.locator(".rulings li")).to_contain_text("Ruled.")
        assert rulings.evaluate("b => b === document.activeElement")


@pytest.mark.parametrize("width", [1280, 360])
def test_a_text_read_late_moves_nothing_the_reader_opened(browser, site, width: int) -> None:
    night = [
        {"name": "Day", "text": "Late day. " * 30, "flavor": "Day words"},
        {"name": "Night", "text": "Late night.", "flavor": "Night words"},
    ]
    with at(browser, site, "/decks/42", width) as page:
        held: list = []
        page.route(TEXT, lambda r: held.append(r))
        rulings = [{"date": "2020-01-01", "text": f"Ruled {n}. " * 12} for n in range(20)]
        answers(page, RULINGS, {"json": {"ok": True, "rulings": rulings}})
        show(page, {"name": "Day", "set": "LEA 1", "img": IMG, "back_img": IMG, "links": []})
        view = page.locator(".cardview.open")
        view.locator(".cv-disc", has_text="Rulings").click()
        view.locator(".rulings li").first.wait_for()
        view.locator("button.flip").click()
        tops = "() => ['.box', '.info'].map(q => document.querySelector('.cardview ' + q).scrollTop)"
        page.evaluate(
            "() => ['.box', '.info'].forEach(q => document.querySelector('.cardview ' + q).scrollTo(0, 200))"
        )
        before = page.evaluate(tops)
        assert max(before) == 200
        links = {"tcgplayer": "https://www.tcgplayer.com/product/1"}
        held[0].fulfill(json={"ok": True, "card": {"name": "Day // Night", "faces": night, "links": links}})
        expect(view.locator(".cardtext")).to_contain_text("Late night.")
        assert page.evaluate(tops) == before
        flip = view.locator("button.flip")
        assert flip.get_attribute("aria-pressed") == "true" and flip.is_visible()
        assert flip.evaluate("b => b === document.activeElement")
        assert "words" not in view.locator(".cardtext").inner_text()
        assert view.locator("[data-shop=tcgplayer]").count() == 1
        assert view.locator(".rulings li").count() == 20


@pytest.mark.parametrize("which", ["button.printrow", ".acts button"])
def test_new_details_leave_the_reader_where_they_are(browser, site, which: str) -> None:
    with at(browser, site, "/decks/42") as page:
        held: list = []
        page.route(TEXT, lambda r: held.append(r))
        page.evaluate(
            """() => { const b = document.createElement("button"); b.textContent = "Add to deck";
              window.MtgPrintings = window.MtgPrintings || {};
              window.MtgCardView.openRead(
                {name: "Zed", set: "LEA 1", text: "Long. ".repeat(400), links: {}}, [b]); }"""
        )
        view = page.locator(".cardview.open")
        view.wait_for()
        settled(page)
        view.locator(which).focus()
        page.evaluate("() => document.querySelector('.cardview .info').scrollTo(0, 60)")
        held[0].fulfill(json={"ok": True, "card": {"name": "Zed", "rank": "77"}})
        expect(view).to_contain_text("77")
        assert view.locator(which).evaluate("b => b === document.activeElement")
        assert page.evaluate("() => document.querySelector('.cardview .info').scrollTop") == 60


@pytest.mark.parametrize("same", [True, False])
def test_the_artist_is_told_when_the_text_is_of_the_printing_on_show(browser, site, same: bool) -> None:
    sid = "0000579f-7b35-4ed3-b44c-db2a538066fe"
    other = sid.replace("0000579f", "1111579f")
    late = {"text": "Its own.", "artist": "Quinton", "price": "0.07", "id": sid if same else other}
    with at(browser, site, "/decks/42") as page:
        answers(page, TEXT, {"json": {"ok": True, "card": {"name": "Zed", **late}}})
        show(page, {"name": "Zed", "set": "LEA 1", "sid": sid})
        view = page.locator(".cardview.open")
        expect(view.locator(".cardtext")).to_contain_text("Its own.")
        assert ("Quinton" in view.inner_text()) is same and ("$0.07" in view.inner_text()) is same
        show(page, {"name": "Zed", "set": "LEA 1", "sid": sid, "finish": "Foil"})
        expect(view.locator(".cardtext")).to_contain_text("Its own.")
        assert "$0.07" not in view.inner_text()


@pytest.mark.parametrize("name", ["Lim-Dul's Vault", "_____", "カース"])
def test_details_land_on_the_card_they_were_asked_for(browser, site, name: str) -> None:
    with at(browser, site, "/decks/42") as page:
        held: list = []
        page.route(TEXT, lambda r: held.append(r))
        ask = "n => { window.MtgCardView.close(); window.MtgCardView.openRead({name: n}, []); }"
        page.evaluate(ask, "_____ Goblin")
        page.evaluate(ask, name)
        text = page.locator(".cardview.open .cardtext")
        poll(page, lambda: len(held) == 2)
        with page.expect_response(TEXT):
            held[0].fulfill(json={"ok": True, "card": {"name": name, "text": "The first, late."}})
        redrawn(page)
        expect(text).to_contain_text("Reading the card text")
        held[1].fulfill(json={"ok": True, "card": {"name": "Another spelling", "text": "Its own."}})
        expect(text).to_contain_text("Its own.")


def test_a_report_row_reads_its_card_through_the_shared_viewer() -> None:
    script = (STATIC / "report.js").read_text(encoding="utf-8")
    assert "View.openRead(" in script and "View.text(" not in script and "View.update(" not in script


def test_a_closed_printings_box_watches_no_sizes(browser, site) -> None:
    with at(browser, site, "/decks/42") as page:
        page.evaluate(
            """() => { const Old = window.ResizeObserver; window.watching = 0;
              window.ResizeObserver = class extends Old {
                observe(e) {
                  if (e.closest(".printpick") && !this.on) { this.on = 1; window.watching++; }
                  super.observe(e); }
                disconnect() { if (this.on) { this.on = 0; window.watching--; } super.disconnect(); } }; }"""
        )
        picker(page, ", deck: true, onWatch: () => Promise.resolve()")
        page.locator(".pptile").first.wait_for()
        page.wait_for_function("() => window.watching > 0")
        before = page.evaluate("() => window.watching")
        page.keyboard.press("Escape")
        page.wait_for_function("() => !document.querySelector('.printpick.open')")
        assert page.evaluate("() => window.watching") < before


@pytest.mark.parametrize("row,path", [("Price history", HISTORY), ("Rulings", RULINGS)])
def test_the_advice_after_a_failure_is_in_sight_on_a_phone(browser, site, row: str, path) -> None:
    with at(browser, site, "/decks/42", 360, 780, has_touch=True, is_mobile=True) as page:
        answers(page, path, refuse(503, "busy", "Come back later."))
        show(page, {**PRICED, "text": "Draw a card. " * 12})
        grow(page)
        page.locator(".cardview .cv-disc", has_text=row).click()
        note = page.locator(".cardview .notice.error")
        note.wait_for()
        settled(page)
        n, b = note.bounding_box(), page.locator(".cardview .box").bounding_box()
        assert n["y"] + n["height"] <= b["y"] + b["height"] + 1, (n, b)
