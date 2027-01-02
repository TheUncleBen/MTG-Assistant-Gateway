from __future__ import annotations

import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest

from .test_row_menus_browser import DECK, box, browser, pick, rows
from .test_viewer_menus_printings_browser import at, grow
from .waits import expect, open_page, redrawn, reload_page, settled

pytest.importorskip("playwright")

__all__ = ["browser", "rows"]

RECT = "e => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; }"
ICON = "b => b.querySelector('svg') ? b.querySelector('svg').innerHTML : ''"
NAMED = """n => { const d = document.createElement('i');
  d.appendChild(window.MtgMenu.icon(n)); return d.firstChild.innerHTML; }"""


@pytest.fixture(scope="module", autouse=True)
def without_waiting(rows) -> Iterator[None]:
    gateway = rows[0].app.state.gateway
    gateway.archidekt.pacer.max_per_minute = 0
    gateway.decks.archidekt_budget.per_window = 10**6
    yield


def _package(id_: str, name: str, formats: str = "Modern") -> dict[str, str]:
    return {"id": id_, "name": name, "line": "alice · 3 cards", "budget": "$", "formats": formats}


@contextmanager
def _packages(browser, rows, query: str, burn: str = "Modern") -> Iterator[Any]:
    body = json.dumps(
        {
            "ok": True,
            "packages": [_package("777", "Ghost ramp"), _package("778", "Burn", burn)],
            "more": False,
        }
    )
    with at(browser, rows, "/lists") as page:
        page.route("**/decks/api/packages**", lambda r: r.fulfill(content_type="application/json", body=body))
        open_page(page, f"{rows[0].base}/decks?show=packages{query}")
        page.wait_for_function("() => /package/.test(document.querySelector('#decks-total')?.textContent)")
        settled(page)
        yield page


@pytest.mark.parametrize(
    ("query", "shown", "words"),
    [
        ("", ["777", "778"], ""),
        ("&q=ghost", ["777"], ""),
        ("&q=RAMP", ["777"], ""),
        ("&q=nothing", [], "No packages matching “nothing”."),
        ("&c=W", [], "No packages match these filters."),
    ],
)
def test_the_filters_of_my_decks_hide_packages_too(
    browser, rows, query: str, shown: list[str], words: str
) -> None:
    with _packages(browser, rows, query) as page:
        seen = page.locator("li.deck.pkg:visible").evaluate_all(
            "es => es.map(e => e.getAttribute('data-deck-id')).sort()"
        )
        assert seen == shown
        n = len(shown)
        assert page.locator("#decks-total").inner_text() == f"{n} package{'' if n == 1 else 's'}"
        empty = page.locator("#pk-empty")
        assert (empty.inner_text() if n == 0 else words) == words
        assert n == 0 or empty.count() == 0 or empty.is_hidden()


def test_typing_in_the_filter_hides_and_shows_packages(browser, rows) -> None:
    with _packages(browser, rows, "") as page:
        field = page.locator("main input[name=q]:visible").first
        field.fill("burn")
        field.press("Enter")
        expect(page.locator("li.deck.pkg[data-deck-id='777']")).to_be_hidden()
        expect(page.locator("li.deck.pkg[data-deck-id='778']")).to_be_visible()
        expect(page.locator("#decks-total")).to_have_text("1 package")


def test_the_gateway_sends_the_shown_name_of_a_decks_format(rows) -> None:
    import httpx

    server, sid = rows
    got = httpx.get(f"{server.base}/api/decks/mine", cookies={"mtg_session": sid}).json()["decks"]
    assert {d["format_label"] for d in got} >= {"Commander"}


def test_clone_in_a_menu_sends_a_number(browser, rows) -> None:
    with at(browser, rows, "/decks?folder=503") as page:
        sent: list[str] = []

        def hold(route) -> None:
            sent.append(route.request.post_data or "")
            route.fulfill(content_type="text/html", body="<title>made</title>")

        page.route("**/decks/42/clone", hold)
        for _ in range(2):
            pick(page, DECK, "Clone deck")
            page.wait_for_function("() => document.title === 'made'")
            open_page(page, f"{rows[0].base}/decks?folder=503")
        numbers = [re.search(r"menu_id=([0-9a-f]{24})", s) for s in sent]
        assert len(numbers) == 2 and all(numbers), sent
        assert numbers[0].group(1) != numbers[1].group(1)


MIDDLE = "e => { const r = e.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; }"


@pytest.mark.parametrize("scale", [1, 2])
def test_every_field_of_the_price_alert_box_has_its_unit_inside(browser, rows, scale: int) -> None:
    with at(browser, rows, "/watchlist", 412, 860) as page:
        pick(page, "#wr-w_one", "Price alert…")
        if scale == 2:
            grow(page)
        fields = box(page).locator(".field:has(input)")
        assert fields.count() == 5
        for i, unit in enumerate(("%", "%", "%", "$", "$")):
            field = fields.nth(i)
            assert "(" not in field.locator("label").inner_text()
            assert field.locator(".unit").inner_text() == unit
            sign, edge = field.locator(".unit").evaluate(RECT), field.locator("input").evaluate(RECT)
            assert sign[0] >= edge[0] and sign[2] <= edge[2] and sign[1] >= edge[1] - 1, (sign, edge)
            field.locator("input").fill("12")
            page.keyboard.press("Home")
            field.locator(".unit").scroll_into_view_if_needed()
            at_x, at_y = field.locator(".unit").evaluate(MIDDLE)
            page.mouse.click(at_x, at_y)
            page.keyboard.type("5")
            assert field.locator("input").input_value() == "125", i
        gaps = fields.evaluate_all(
            "es => es.slice(1).map((e, i) => Math.round(e.getBoundingClientRect().top - "
            "es[i].getBoundingClientRect().bottom))"
        )
        assert len(set(gaps)) == 1, gaps


def test_the_main_button_of_a_box_has_the_picture_of_its_verb(browser, rows) -> None:
    with at(browser, rows, "/decks?folder=503") as page:
        pictures = {n: page.evaluate(NAMED, n) for n in ("check", "moveto")}
        pick(page, DECK, "Rename…")
        assert box(page).locator(".acts .primary").evaluate(ICON) == pictures["check"]
        page.keyboard.press("Escape")
        pick(page, DECK, "Move to folder…")
        expect(box(page).locator(".acts .primary")).to_have_text("Move")
        assert box(page).locator(".acts .primary").evaluate(ICON) == pictures["moveto"]
        open_page(page, f"{rows[0].base}/decks")
        for words, picture in (("Rename", "check"), ("Move", "moveto")):
            pick(page, "li.folder[data-folder-id='504']", words)
            main = box(page).locator(".acts .primary")
            main.wait_for()
            assert main.evaluate(ICON) == pictures[picture], words
            page.keyboard.press("Escape")
            box(page).wait_for(state="detached")


@pytest.mark.parametrize("known", [True, False])
def test_move_to_folder_on_home_has_the_decks_folder_chosen(browser, rows, known: bool) -> None:
    server, _ = rows
    with at(browser, rows, "/decks/42") as page:
        open_page(page, f"{server.base}/")
        tile = page.locator(".recent .rd[data-deck-id='42']")
        tile.wait_for()
        if not known:
            tile.evaluate("e => e.removeAttribute('data-folder')")
        tile.locator(".kebab").click()
        page.locator(".ctxmenu [role=menuitem]", has_text="Move to folder…").click()
        chosen = box(page).locator("input[type=radio]:checked")
        chosen.wait_for(state="attached")
        assert chosen.get_attribute("value") == "503"


@pytest.mark.parametrize(("query", "shown"), [("&format=modern", ["777", "778"]), ("&format=commander", [])])
def test_the_format_filter_reads_the_formats_of_a_package(browser, rows, query, shown) -> None:
    with _packages(browser, rows, query) as page:
        seen = page.locator("li.deck.pkg:visible").evaluate_all(
            "es => es.map(e => e.getAttribute('data-deck-id')).sort()"
        )
        assert seen == shown


def test_a_package_for_any_format_stays_with_a_format_filter(browser, rows) -> None:
    with _packages(browser, rows, "&format=commander", burn="") as page:
        seen = page.locator("li.deck.pkg:visible").evaluate_all(
            "es => es.map(e => e.getAttribute('data-deck-id'))"
        )
        assert seen == ["778"]


@pytest.mark.parametrize("known", [None, "777"])
def test_a_folder_that_could_not_be_read_is_not_called_no_folder(browser, rows, known) -> None:
    server, _ = rows
    with at(browser, rows, "/decks/42") as page:
        page.route("**/api/decks/mine**", lambda r: r.fulfill(status=503, body='{"ok":false}'))
        open_page(page, f"{server.base}/")
        tile = page.locator(".recent .rd[data-deck-id='42']")
        tile.wait_for()
        tile.evaluate(
            "(e, v) => v ? e.setAttribute('data-folder', v) : e.removeAttribute('data-folder')", known
        )
        tile.locator(".kebab").click()
        page.locator(".ctxmenu [role=menuitem]", has_text="Move to folder…").click()
        expect(box(page).locator(".boxnote")).to_have_text(
            "The deck's folder could not be read. Pick the folder it goes to."
        )
        go = box(page).locator(".acts .primary")
        assert box(page).locator("input[type=radio]:checked").count() == 0 and go.is_disabled()
        box(page).locator("input[type=radio]").nth(1).check()
        assert go.is_enabled()


def test_clone_deck_has_one_place_in_every_deck_menu(browser, rows) -> None:
    with at(browser, rows, "/decks?folder=503") as page:
        seen = []
        for own in ("1", "0"):
            page.locator(DECK).evaluate("(e, own) => e.setAttribute('data-own', own)", own)
            page.locator(f"{DECK} .kebab").first.click()
            page.locator(".ctxmenu [role=menuitem]").first.wait_for()
            seen.append([w.strip() for w in page.locator(".ctxmenu [role=menuitem]").all_inner_texts()][2:5])
            page.keyboard.press("Escape")
        assert seen[0] == seen[1] == ["Clone deck", "Goldfish", "Run test"]


def test_an_empty_name_is_asked_for_in_one_pattern(browser, rows) -> None:
    with at(browser, rows, "/decks?folder=503") as page:
        pick(page, DECK, "Rename…")
        box(page).locator("input").first.fill("")
        box(page).locator(".acts .primary").click()
        assert box(page).locator(".field-err").inner_text() == "Give the deck a name."
        open_page(page, f"{rows[0].base}/decks")
        pick(page, "li.folder[data-folder-id='504']", "Rename…")
        box(page).locator("input").first.fill("")
        box(page).locator(".acts .primary").click()
        assert box(page).locator(".field-err").inner_text() == "Give the folder a name."
        page.keyboard.press("Escape")
        page.locator("[data-new-folder]").first.click()
        box(page).locator(".acts .primary").click()
        assert box(page).locator(".field-err").inner_text() == "Give the folder a name."


def test_compare_lists_the_decks_by_name_and_says_deck_list(browser, rows) -> None:
    decks = [{"id": i, "name": n} for i, n in ((1, "Zada"), (2, "aesi"), (3, "Muldrotha"))]
    with at(browser, rows, "/decks?folder=503") as page:
        page.route(
            "**/api/decks/mine**",
            lambda r: r.fulfill(
                content_type="application/json", body=json.dumps({"ok": True, "decks": decks})
            ),
        )
        pick(page, DECK, "Compare with…")
        options = box(page).locator("#mb-cmp option")
        options.first.wait_for(state="attached")
        assert options.all_inner_texts()[:4] == ["aesi", "Muldrotha", "Zada", "A pasted deck list"]
        assert box(page).locator("summary").inner_text().strip() == "Paste a deck list instead"


LINES = """e => { const r = document.createRange(), t = new Set(); r.selectNodeContents(e);
  for (const q of r.getClientRects()) if (q.width) t.add(Math.round(q.top)); return t.size; }"""


@pytest.mark.parametrize(("width", "scale"), [(600, 1), (884, 1), (1280, 1), (412, 1), (1280, 2)])
def test_the_counter_stands_on_the_line_of_the_error(browser, rows, width: int, scale: int) -> None:
    with at(browser, rows, "/decks?folder=503", width, 860) as page:
        page.locator("a.btn-primary[href^='/decks/new']").first.click()
        if scale == 2:
            grow(page)
        assert page.locator("label[for=name]").inner_text() == "Deck name (required)"
        page.locator("button[form=ndf]").click()
        error, count = (
            page.locator(".nd-name .field-err").evaluate(RECT),
            page.locator(".nd-cnt").evaluate(RECT),
        )
        field = page.locator("#name").evaluate(RECT)
        assert abs((error[1] + error[3]) - (count[1] + count[3])) <= 6 and count[0] >= error[2]
        assert abs(count[2] - field[2]) <= 1
        gap = (
            "e => e.getBoundingClientRect().top"
            " - e.closest('.field').querySelector('label').getBoundingClientRect().bottom"
        )
        other = "e => e.nextElementSibling.querySelector('.sel, select, button').getBoundingClientRect().top"
        assert page.locator("#name").evaluate(gap) >= 4
        if width == 1280 and scale == 1:
            assert abs(page.locator(".nd-name").evaluate(other) - field[1]) <= 1


@pytest.mark.parametrize("width", [360, 884])
def test_the_note_of_a_kept_draft_keeps_clear_of_the_deck_name(browser, rows, width: int) -> None:
    with at(browser, rows, "/decks?folder=503", width, 860) as page:
        page.locator("a.btn-primary[href^='/decks/new']").first.click()
        page.locator("#name").fill("Kept words")
        page.wait_for_function(
            "() => Object.keys(localStorage).concat(Object.keys(sessionStorage)).some("
            "k => String(localStorage[k] || sessionStorage[k]).includes('Kept words'))"
        )
        reload_page(page)
        note = page.locator("#ndf > .draft-note")
        if not note.is_visible():
            page.locator("a.btn-primary[href^='/decks/new']").first.click()
        note.wait_for()
        label = page.locator("label[for=name]").evaluate(RECT)
        assert label[1] - note.evaluate(RECT)[3] >= 8


def test_the_preview_tile_of_new_deck_grows_with_the_text(browser, rows) -> None:
    with at(browser, rows, "/decks?folder=503", 884, 1100) as page:
        page.locator("a.btn-primary[href^='/decks/new']").first.click()
        grow(page)
        assert page.locator(".nd-pf").evaluate(LINES) == 1


@pytest.mark.parametrize("name", ["Brews", "Commander decks in progress and testing builds for Friday Night"])
def test_a_long_folder_name_has_the_whole_row_in_new_deck(browser, rows, name: str) -> None:
    with at(browser, rows, "/decks?folder=503", 1280, 900) as page:
        page.route(
            "**/decks/api/folders",
            lambda r: r.fulfill(
                content_type="application/json",
                body=json.dumps(
                    {"ok": True, "root_id": 1, "folders": [{"id": 503, "name": name, "depth": 1}]}
                ),
            ),
        )
        page.locator("a.btn-primary[href^='/decks/new']").first.click()
        folder = page.locator("#nd-folder-btn")
        expect(folder).to_contain_text(name)
        redrawn(page)
        game = page.locator(".nd-game").evaluate(RECT)
        assert folder.evaluate(LINES) <= 2
        assert (game[1] >= folder.evaluate(RECT)[3]) is (name != "Brews")


@pytest.mark.parametrize("scale", [1, 2])
def test_the_first_visibility_choice_is_as_far_from_the_text_as_from_the_next(
    browser, rows, scale: int
) -> None:
    with at(browser, rows, "/decks?folder=503", 1280, 900) as page:
        page.locator(".decks-select").click()
        page.locator("li.deck .chk input").first.check(force=True)
        page.evaluate("() => document.querySelector('[data-box-open=decks-bulk-vis]').click()")
        if scale == 2:
            grow(page)
        settled(page)
        words = page.locator("#decks-bulk-vis .body p").first.evaluate(RECT)
        first, second = (
            page.locator("#decks-bulk-vis input[type=radio]").nth(i).evaluate(RECT) for i in (0, 1)
        )
        assert abs((first[1] - words[3]) - (second[1] - first[3])) <= 4, (words, first, second)


def test_opening_the_pasted_list_names_it_in_the_deck_field_and_closing_brings_the_deck_back(
    browser, rows
) -> None:
    decks = [{"id": i, "name": n} for i, n in ((1, "Zada"), (2, "aesi"))]
    with at(browser, rows, "/decks?folder=503") as page:
        page.route(
            "**/api/decks/mine**",
            lambda r: r.fulfill(
                content_type="application/json", body=json.dumps({"ok": True, "decks": decks})
            ),
        )
        pick(page, DECK, "Compare with…")
        deck, fold = box(page).locator("#mb-cmp"), box(page).locator("summary")
        deck.wait_for(state="attached")
        deck.evaluate("e => { e.value = '1'; e.dispatchEvent(new Event('change', {bubbles: true})); }")
        fold.click()
        assert deck.input_value() == "list" and box(page).locator("details").get_attribute("open") is not None
        fold.click()
        assert deck.input_value() == "1" and box(page).locator("details").get_attribute("open") is None
        fold.click()
        box(page).locator("textarea").fill("1 Sol Ring")
        box(page).locator("textarea").fill("")
        fold.click()
        assert deck.input_value() == "1"
        fold.click()
        box(page).locator("textarea").fill("1 Sol Ring")
        fold.click()
        assert deck.input_value() == "list"


@pytest.mark.parametrize("width", [884, 1280])
def test_the_picture_of_the_new_deck_preview_keeps_its_size(browser, rows, width: int) -> None:
    with at(browser, rows, "/decks/new", width, 860) as page:
        page.locator(".ndtile .thumb").wait_for()
        size = page.locator(".ndtile .thumb").evaluate("e => [e.offsetWidth, e.offsetHeight]")
        grow(page)
        assert page.locator(".ndtile .thumb").evaluate("e => [e.offsetWidth, e.offsetHeight]") == size
