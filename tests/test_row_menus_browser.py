from __future__ import annotations

import re
import time
from collections.abc import Iterator

import pytest

from .test_kept_theme_13_browser import SPLIT_WORDS
from .test_menus_browser import _exe, _seed_rows, _server
from .test_viewer_menus_printings_browser import answers, at, grow, refuse
from .waits import expect, open_page, poll, settled

pytest.importorskip("playwright")

CONTENTS = re.compile(r".*/decks/api/folders/\d+/contents$")
JOB = re.compile(r".*/decks/api/folders/jobs/.*")
EXPORT = re.compile(r".*/decks/api/decks/42/export$")


@pytest.fixture(scope="module")
def rows(tmp_path_factory) -> Iterator[tuple]:
    s = _server(tmp_path_factory.mktemp("row_menus"))
    try:
        sid = _seed_rows(s)
        s.db.put_card_model("sol ring", "Sol Ring", "{}", "user-1", int(time.time()))
        yield s, sid
    finally:
        s.stop()


@pytest.fixture(scope="module")
def browser(rows) -> Iterator:
    from playwright.sync_api import sync_playwright

    exe = _exe()
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=exe)
        try:
            yield b
        finally:
            b.close()


def pick(page, row: str, words: str) -> None:
    page.locator(f"{row} .kebab").first.click()
    page.locator(".ctxmenu [role=menuitem]", has_text=words).first.click()


def box(page):
    return page.locator(".mtgbox[role=dialog]:not([hidden])")


DECK = "li.deck[data-deck-id='42']"
FOLDER = "li.folder[data-folder-id='504']"
BREWS = "/decks?folder=503"


@pytest.mark.parametrize("scale", [1, 2])
def test_the_copies_row_of_a_binder_card_splits_no_word_and_keeps_its_buttons_together(
    browser, rows, scale: int
) -> None:
    with at(browser, rows, "/collection?view=grid", 360, 780, has_touch=True, is_mobile=True) as page:
        page.locator("ul.collgrid li.c .kebab").first.click()
        if scale == 2:
            grow(page)
        row = page.locator(".ctxmenu .mqty")
        assert row.locator(".lbl").inner_text() == "Copies"
        assert row.evaluate(SPLIT_WORDS) == []
        edge = row.bounding_box()
        parts = [row.locator(s).bounding_box() for s in ("button >> nth=0", ".n", "button >> nth=1")]
        mids = [p["y"] + p["height"] / 2 for p in parts]
        assert max(mids) - min(mids) <= 2, parts
        assert parts[0]["x"] + parts[0]["width"] <= parts[1]["x"] and parts[1]["x"] < parts[2]["x"]
        assert edge["x"] + edge["width"] - parts[2]["x"] - parts[2]["width"] <= 16, (edge, parts)


def test_cloning_and_opening_a_deck_have_one_name_in_every_menu(browser, rows) -> None:
    seen: list[str] = []
    with at(browser, rows, BREWS) as page:
        for path, row in (
            (BREWS, DECK),
            ("/proposals", ".pr-table .tr:not(.th,.group)"),
            ("/history", ".hy-table .tr:not(.th,.daygroup,.group)"),
            ("/reports", ".rp-t .tr:has(.title a)"),
        ):
            open_page(page, rows[0].base + path)
            page.locator(f"{row} .kebab").first.click()
            items = page.locator(".ctxmenu [role=menuitem]")
            items.first.wait_for()
            seen += [t.strip() for t in items.all_inner_texts()]
    assert "Clone deck" in seen and seen.count("Open deck") >= 2, seen
    assert not {"Clone", "Clone into my decks", "Open the deck"} & set(seen), seen


def test_the_card_model_menus_icons_say_the_same_as_elsewhere(browser, rows) -> None:
    with at(browser, rows, "/history/models") as page:
        page.locator(".mm-item .kebab").first.click()
        menu = page.locator(".ctxmenu")
        drawn = menu.locator("[role=menuitem]", has_text="Show what's saved").locator("svg").inner_html()
        row = page.locator(".mm-item .mm-sum svg.chev").first.inner_html()
        plain = "() => { const d = document.createElement('i'); d.appendChild(window.MtgMenu.icon('eye'));"
        eye = page.evaluate(plain + " return d.firstChild.innerHTML; }")
        opens = menu.locator("[role=menuitem]", has_text="Open card").locator("svg").inner_html()
        assert opens == eye and re.findall(r"d=.([^'\"]+)", drawn) == re.findall(r"d=.([^'\"]+)", row)


TEXTS = {
    "ok": True,
    "name": "Sample",
    "archidekt": "1 Sol Ring\n" * 80,
    "plain": "1 Sol Ring",
    "side": "1 Opt",
}


@pytest.mark.parametrize(
    "width,scale", [(360, 1), (360, 2), (412, 1), (412, 2), (600, 2), (720, 2), (834, 2), (1280, 1)]
)
def test_every_export_box_shows_its_chosen_tab_and_all_its_tabs(
    browser, rows, width: int, scale: int
) -> None:
    with at(browser, rows, BREWS, width, 860) as page:
        answers(page, EXPORT, {"json": {**TEXTS, "files": [{"label": "CSV", "href": "/x.csv"}]}})
        pick(page, DECK, "Export…")
        tabs = box(page).locator("[role=tab]")
        tabs.first.wait_for()
        if scale == 2:
            grow(page)
        box(page).locator("textarea").focus()
        looks = tabs.evaluate_all(
            "es => es.map(e => { const c = getComputedStyle(e);"
            " return [e.getAttribute('aria-selected'), c.backgroundColor, c.boxShadow].join('|'); })"
        )
        chosen = [x.split("|", 1)[1] for x in looks if x.startswith("true")]
        rest = [x.split("|", 1)[1] for x in looks if x.startswith("false")]
        assert len(chosen) == 1 and len(rest) == 3 and chosen[0] not in rest, looks
        assert page.evaluate(
            "() => { const b = document.querySelector('.mtgbox[role=dialog]:not([hidden]) .body');"
            " const r = b.getBoundingClientRect();"
            " return b.scrollWidth <= b.clientWidth && [...b.querySelectorAll('[role=tab]')]"
            ".every(t => t.getBoundingClientRect().right <= r.right + 1); }"
        )
        if width < 600:
            settled(page)
            pane, text, acts = box(page).evaluate(
                "b => ['.xpane', 'textarea', '.acts'].map((q, i) => {"
                " const r = b.querySelector(q).getBoundingClientRect(); return i < 2 ? r.bottom : r.top; })"
            )
            assert abs(text - pane) <= 1, (text, pane)
            assert scale == 2 or acts - text <= 24, (text, acts)
        copy = box(page).locator(".acts button", has_text="Copy")
        assert "primary" in copy.get_attribute("class")
        tabs.filter(has_text="Files").click()
        assert box(page).locator(".files a").is_visible() and copy.is_hidden()


def holds(c: dict) -> dict:
    return {"json": {"ok": True, "name": "Archive", **c}}


@pytest.mark.parametrize(
    "counts,lines,after",
    [
        (
            {"decks": 0, "packages": 0, "folders": 0},
            ["The folder itself"],
            "Archidekt deletes everything in one step, which can't be undone.",
        ),
        (
            {"decks": 1, "packages": 0, "folders": 0},
            [
                "1 deck: it gets a snapshot under History first (no copy on Archidekt, and a snapshot "
                "can't be restored onto a deleted deck)",
                "The folder itself",
            ],
            "The gateway makes the snapshot first and stops if it fails. Then Archidekt deletes everything "
            "in one step, which can't be undone.",
        ),
        (
            {"decks": 2, "packages": 1, "folders": 1},
            [
                "2 decks: each gets a snapshot under History first (no copy on Archidekt, and a snapshot "
                "can't be restored onto a deleted deck)",
                "1 card package: no snapshot or copy, it is lost",
                "1 folder inside it, and the folder itself",
            ],
            "The gateway makes the snapshots first and stops if any of them fails. Then Archidekt deletes "
            "everything in one step, which can't be undone.",
        ),
    ],
    ids=["empty", "one-deck", "all"],
)
def test_delete_folder_lists_only_what_is_there(browser, rows, counts: dict, lines: list, after: str) -> None:
    with at(browser, rows, "/decks") as page:
        answers(page, CONTENTS, holds(counts))
        pick(page, FOLDER, "Delete folder…")
        box(page).locator("li").first.wait_for()
        assert box(page).locator("li").all_inner_texts() == lines
        assert box(page).locator(".body p").all_inner_texts()[-1] == after


@pytest.mark.parametrize("fid,word", [(None, "here"), (505, "yet")])
def test_a_backup_folder_is_only_called_deletable_later_when_it_is(browser, rows, fid, word: str) -> None:
    with at(browser, rows, "/decks") as page:
        bad = {"ok": False, "error": "backup_inside", "message": "It can't go.", "backup_folder_id": fid}
        answers(page, CONTENTS, {"status": 409, "json": bad})
        pick(page, FOLDER, "Delete folder…")
        expect(box(page).locator("h2")).to_have_text(f"“Archive” can't be deleted {word}")


def test_a_lost_connection_while_a_folder_is_being_deleted_is_not_called_nothing_changed(
    browser, rows
) -> None:
    with at(browser, rows, "/decks") as page:
        answers(page, CONTENTS, holds({"decks": 1, "packages": 0, "folders": 0}))
        page.route(
            re.compile(r".*/decks/api/folders/504/delete$"),
            lambda r: r.fulfill(json={"ok": True, "job": {"id": "j1"}}),
        )
        asked: list[int] = []

        def job(route) -> None:
            asked.append(1)
            if len(asked) == 1:
                route.abort()
            else:
                route.fulfill(
                    json={"ok": True, "job": {"id": "j1", "state": "failed", "message": "It stopped."}}
                )

        page.route(JOB, job)
        pick(page, FOLDER, "Delete folder…")
        page.locator("#mb-typed").fill("Archive")
        page.locator(".mtgbox .acts button", has_text="Delete folder").click()
        poll(page, lambda: len(asked) == 1)
        expect(page.locator(".mtgbox .progress")).to_have_text("Saving every deck first…")
        expect(page.locator(".mtgbox .notice.error").first).to_have_text("It stopped.")


def test_a_failed_read_leaves_no_reading_line_and_says_what_happened(browser, rows) -> None:
    with at(browser, rows, "/decks") as page:
        answers(page, CONTENTS, refuse(503, "unavailable", "Archidekt is resting."))
        pick(page, FOLDER, "Delete folder…")
        expect(box(page).locator(".boxnote")).to_have_text("Archidekt is resting.")
        assert box(page).locator(".loading").count() == 0


@pytest.mark.parametrize("path,opener", [(BREWS, "Delete deck…"), ("/decks/42/delete", "")])
def test_the_button_of_a_typed_delete_names_its_reason_and_waits_for_the_name(
    browser, rows, path: str, opener: str
) -> None:
    with at(browser, rows, path) as page:
        if opener:
            pick(page, DECK, opener)
        go = box(page).locator(".acts button.danger, .acts button.btn-danger")
        go.wait_for()
        poll(page, lambda: go.is_disabled())
        why = page.locator("#" + go.get_attribute("aria-describedby"))
        assert why.inner_text() == "Type the deck's name to confirm"
        name = re.search(r"“(.+)”", box(page).locator("h2").inner_text()).group(1)
        box(page).locator(".body input[type=text]").fill(name)
        assert go.is_enabled()


def test_the_compare_box_takes_a_deck_a_link_or_a_pasted_list(browser, rows) -> None:
    with at(browser, rows, BREWS) as page:

        def opened():
            open_page(page, rows[0].base + BREWS)
            pick(page, DECK, "Compare with…")
            page.locator("#mb-cmp").wait_for(state="attached")
            return box(page)

        def goes(b) -> str:
            with page.expect_navigation():
                b.locator(".acts button", has_text="Compare").click()
            return page.url.split("/decks/42/compare")[1]

        b = opened()
        b.locator("#mb-cmp").select_option("202")
        assert goes(b) == "?with=202"
        b = opened()
        b.locator("#mb-cmp").select_option("any")
        b.locator(".acts button", has_text="Compare").click()
        expect(b.locator(".boxnote")).to_contain_text("Pick a deck")
        b.locator("#mb-ref").fill("201")
        assert goes(b) == "?with=201"
        b = opened()
        b.locator("summary", has_text="Paste a deck list instead").click()
        b.get_by_label("Paste a deck list").fill("1 Sol Ring")
        assert goes(b) == "?paste=1+Sol+Ring"
        expect(page.locator("main")).to_contain_text("the pasted list")


def test_one_cards_price_alert_box_keeps_every_explanation(browser, rows) -> None:
    with rows[0].db.tx() as c:
        c.execute("UPDATE watch_cards SET added_price = 1238.5 WHERE id = 'w_one'")
    with at(browser, rows, "/watchlist") as page:
        shown = page.locator("#wx-w_one form .ui-hint").all_text_contents()
        assert len(shown) == 2, shown
        pick(page, "#wr-w_one", "Price alert…")
        assert box(page).locator(".ui-hint").all_text_contents() == shown
        save = box(page).locator(".acts button", has_text="Save price alert")
        assert save.locator("svg").count() == 1


def test_the_collaborator_box_explains_in_normal_text(browser, rows) -> None:
    with at(browser, rows, "/decks/42/settings") as page:
        page.evaluate(
            "() => { const f = document.querySelector('#collabname').form;"
            " document.querySelector('#collabname').removeAttribute('data-options');"
            " f.elements.username.value = 'bob'; f.requestSubmit(); }"
        )
        text = box(page).locator(".body p")
        text.wait_for()
        look = "e => [getComputedStyle(e).fontSize, getComputedStyle(e).color]"
        assert text.evaluate(look) == box(page).locator(".body").evaluate(look)


def test_folder_names_are_indented_with_the_character_the_lists_know(browser, rows) -> None:
    with at(browser, rows, "/decks") as page:
        page.locator("[data-new-folder]").first.click()
        opts = page.locator("#mb-finside option")
        opts.first.wait_for(state="attached")
        names = opts.evaluate_all("es => es.map(e => e.textContent)")
        assert "Commander" in names and "\u2003Brews" in names, names


def test_compare_is_one_box_on_the_deck_page_and_on_a_tile(browser, rows) -> None:
    seen = []
    for path, more in ((BREWS, False), ("/decks/42", True)):
        with at(browser, rows, path) as page:
            if more:
                page.locator("button[aria-label='More: the deck menu']").click()
                page.locator(".ctxmenu [role=menuitem]", has_text="Compare with…").click()
            else:
                pick(page, DECK, "Compare with…")
            page.locator("#mb-cmp").wait_for(state="attached")
            seen.append(
                box(page).evaluate(
                    "b => [b.querySelector('h2').textContent,"
                    " ...[...b.querySelectorAll('label, summary, option, textarea, .acts button')]"
                    ".map(e => e.getAttribute('aria-label') || e.textContent.trim())]"
                )
            )
    assert seen[0] == seen[1]


def test_the_steppers_of_both_card_menus_look_the_same(browser, rows) -> None:
    look = (
        "e => { const c = getComputedStyle(e); return [c.width, c.height, c.borderTopColor,"
        " c.backgroundColor, c.fontSize, c.fontWeight, c.borderTopLeftRadius]; }"
    )
    seen = []
    for path, row in (("/collection?view=grid", "ul.collgrid li.c"), ("/decks/42", ".deckview [data-card]")):
        with at(browser, rows, path) as page:
            page.locator(row).first.click(button="right")
            seen.append(page.locator(".ctxmenu button.step").last.evaluate(look))
    assert seen[0] == seen[1]


def comparing(page):
    pick(page, DECK, "Compare with…")
    page.locator("#mb-cmp").wait_for(state="attached")
    return box(page)


def test_a_deck_chosen_after_a_kept_list_is_the_one_compared(browser, rows) -> None:
    with at(browser, rows, BREWS) as page:
        b = comparing(page)
        first = b.locator("#mb-cmp").input_value()
        b.locator("summary", has_text="Paste a deck list instead").click()
        b.get_by_label("Paste a deck list").fill("1 Sol Ring")
        b.locator("#mb-cmp").select_option("any")
        b.locator("#mb-ref").fill("201")
        b.locator(".acts button", has_text="Cancel").click()
        b.wait_for(state="detached")
        b = comparing(page)
        assert b.locator("#mb-cmp").input_value() == "any"
        b.locator("button", has_text="Discard").click()
        assert b.locator("#mb-cmp").input_value() == first and b.locator("#mb-ref").is_hidden()
        b.get_by_label("Paste a deck list").fill("1 Sol Ring")
        b.locator("#mb-cmp").select_option("202")
        with page.expect_navigation():
            b.locator(".acts button", has_text="Compare").click()
        assert page.url.endswith("/compare?with=202")


def test_the_compare_box_shows_and_keeps_what_it_will_compare(browser, rows) -> None:
    with at(browser, rows, BREWS) as page:
        b = comparing(page)
        first = b.locator("#mb-cmp").input_value()
        b.locator("summary", has_text="Paste a deck list instead").click()
        b.get_by_label("Paste a deck list").fill("1 Sol Ring")
        assert b.locator("#mb-cmp").input_value() == "list"
        b.locator(".acts button", has_text="Cancel").click()
        b.wait_for(state="detached")
        b = comparing(page)
        assert b.locator("#mb-cmp").input_value() == "list"
        b.locator("#mb-cmp").select_option("202")
        b.locator(".acts button", has_text="Cancel").click()
        b.wait_for(state="detached")
        b = comparing(page)
        assert b.locator("#mb-cmp").input_value() == "202"
        b.locator("#mb-cmp").select_option("list")
        b.get_by_label("Paste a deck list").fill("")
        assert b.locator("#mb-cmp").input_value() == first
        b.locator("#mb-cmp").select_option("any")
        b.locator("#mb-ref").fill("201")
        b.get_by_label("Paste a deck list").fill("1 Sol Ring")
        b.get_by_label("Paste a deck list").fill("")
        assert b.locator("#mb-cmp").input_value() == "any"
        b.locator("#mb-ref").fill("")
        b.locator("#mb-cmp").select_option("list")
        b.locator(".acts button", has_text="Compare").click()
        expect(b.locator(".boxnote")).to_contain_text("Pick a deck")
        b.get_by_label("Paste a deck list").fill("1 Sol Ring")
        with page.expect_navigation():
            b.locator(".acts button", has_text="Compare").click()
        assert "paste=1" in page.url and "with=" not in page.url and "source=" not in page.url


def test_the_price_alert_box_has_the_words_of_the_row(browser, rows) -> None:
    with at(browser, rows, "/watchlist") as page:
        page.evaluate(
            """() => document.querySelectorAll("[name=alert_above]").forEach(i => {
              i.closest(".ui-unit").querySelector(".unit").textContent = "€"; })"""
        )
        pick(page, "#wr-w_one", "Price alert…")
        field = box(page).locator(".field", has=page.get_by_label("Price rises above", exact=True))
        assert field.locator("label").inner_text() == "Price rises above"
        assert field.locator(".ui-unit .unit").inner_text() == "€"


def test_compare_says_when_your_decks_could_not_be_read(browser, rows) -> None:
    with at(browser, rows, BREWS) as page:
        answers(page, re.compile(r".*/api/decks/mine$"), refuse(503, "unavailable", "Archidekt is resting."))
        b = comparing(page)
        expect(b.locator(".boxnote")).to_have_text("Archidekt is resting.")
        assert b.locator("#mb-ref").is_visible()


def test_signed_out_while_a_folder_is_being_deleted_is_not_called_nothing_changed(browser, rows) -> None:
    with at(browser, rows, "/decks") as page:
        answers(page, CONTENTS, holds({"decks": 1, "packages": 0, "folders": 0}))
        answers(page, re.compile(r".*/folders/504/delete$"), {"json": {"ok": True, "job": {"id": "j1"}}})
        answers(page, JOB, refuse(401, "unauthenticated", "Sign in."))
        pick(page, FOLDER, "Delete folder…")
        page.locator("#mb-typed").fill("Archive")
        box(page).locator(".acts button", has_text="Delete folder").click()
        said = box(page).locator(".body .notice.error")
        expect(said).to_contain_text("may still be deleting the folder")
        assert "nothing was changed" not in said.inner_text()
        assert box(page).locator(".acts a", has_text="Sign in").is_visible()
