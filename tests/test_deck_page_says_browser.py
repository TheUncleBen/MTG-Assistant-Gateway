from __future__ import annotations

import copy
import re
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from mtg_gateway import deckpage

from .test_deck_extras_browser import Server, _chromium, _link, _open_from_deck_menu, _page, _seed
from .test_popup_layout_browser import REFUSED
from .waits import expect, open_page, poll, quiet, resize, settled, styled

EDIT = re.compile(r"/api/v1/decks/42/edit$")
ROOT = Path(deckpage.__file__).parent / "static"
BUSY = "Archidekt is busy right now and did not take the change. Wait a minute before the next try."
BIG = "html{font-size:200%}"


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    s = Server(tmp_path_factory.mktemp("says"), writes_enabled=True)
    _seed(s.ark)
    for row in s.ark.decks[42]["cards"][::4]:
        if "Commander" not in (row["categories"] or []):
            row["card"]["oracleCard"]["manaCost"] = "{3}{W}{U}{B}{R}{G}"
    for row in s.ark.decks[42]["cards"][2::4]:
        if "Commander" not in (row["categories"] or []):
            row["card"]["oracleCard"]["manaCost"] = "{2}"
    s.start()
    s.sid = _link(s)
    try:
        yield s
    finally:
        s.stop()


@pytest.fixture
def go(server):
    exe = _chromium()
    with sync_playwright() as p:
        opened = []

        def _go(
            path: str = "/decks/42?view=text", width: int = 1280, theme: str = "light", big: bool = False
        ):
            browser, page, errors = _page(p, server, server.sid, width, theme, exe)
            opened.append((browser, errors))
            open_page(page, server.base + path)
            if big:
                styled(page, BIG)
                quiet(page)
            return page

        yield _go
        for browser, errors in opened:
            browser.close()
            assert errors == []


def _menu(page, name: str = "Sol Ring"):
    page.locator(f".deckview .row[data-card='{name}']").first.click(button="right")
    menu = page.locator(".ctxmenu")
    menu.wait_for()
    return menu


def _pick(page, menu, text: str) -> None:
    item = menu.locator("[role=menuitem]", has_text=text).first
    if not item.is_visible():
        menu.locator("button.ghead.fold").click()
    item.click()


@pytest.mark.parametrize(
    ("state", "words"),
    [("", "anyone can open it"), ("private", "only you can open it"), ("unlisted", "anyone with the link")],
)
def test_share_says_who_can_open_the_archidekt_link(go, server, state: str, words: str) -> None:
    did = {"": 42, "private": 61, "unlisted": 62}[state]
    if state:
        deck = server.ark.decks[did] = copy.deepcopy(server.ark.decks[42])
        deck.update({"id": did, state: True})
    page = go(f"/decks/{did}?view=text")
    page.locator(".banner .deckmenu").click()
    page.locator(".ctxmenu [role=menuitem]", has_text="Share").click()
    assert words in page.locator(".mtgbox .sharerow", has_text="Copy Archidekt link").inner_text()


def test_a_help_request_names_the_next_page_and_shows_its_checks_beside_the_button(go) -> None:
    page = go(width=390)
    box = _open_from_deck_menu(page, "Deck help…", "help")
    button = box.locator(".acts button.primary")
    assert button.inner_text().strip() == "Review the request" and button.is_enabled()
    why = page.locator("#" + button.get_attribute("aria-describedby"))
    assert "Deck tags: Combo" in why.inner_text() and why.is_visible()
    assert box.locator(".acts").evaluate("(a, w) => a.contains(document.getElementById(w))", "dx-help-why")


def test_a_help_request_without_a_deck_tag_cannot_be_sent(go, server) -> None:
    server.ark.decks[63] = {**copy.deepcopy(server.ark.decks[42]), "id": 63}
    box = _open_from_deck_menu(go("/decks/63?view=text"), "Deck help…", "help")
    assert box.locator(".acts button.primary").is_disabled()
    assert "No deck tags" in box.locator(".acts").inner_text()


@pytest.mark.parametrize("width", [360, 1280])
def test_the_reason_of_add_a_package_stands_with_its_button(go, width: int) -> None:
    page = go(width=width)
    page.evaluate("() => window.MtgDeckExtras.open('package', {})")
    box = page.locator("#package")
    settled(page)
    why = box.locator(".acts #dx-pkg-why")
    expect(why).to_be_visible()
    assert "link or ID" in why.inner_text()
    gap = (
        "(w) => Math.min(...[...w.closest('.acts').querySelectorAll('button')].map((b) =>"
        " b.getBoundingClientRect().top)) - w.getBoundingClientRect().bottom"
    )
    assert 0 <= why.evaluate(gap) <= 24


def test_a_package_box_tells_the_risk_in_words_not_in_a_label(go) -> None:
    page = go()
    page.evaluate("() => window.MtgDeckExtras.open('package', {})")
    box = page.locator("#package")
    settled(page)
    assert "High risk when it adds more than 10 cards." in box.inner_text()
    assert box.locator(".ui-lbl", has_text="more than 10 cards").count() == 0
    assert "also wait for you to confirm" in box.inner_text()


def test_the_add_a_category_box_without_templates_shows_the_way_to_make_one(go) -> None:
    page = go()
    page.route("**/decks/api/templates", lambda r: r.fulfill(json={"ok": True, "templates": []}))
    page.locator(".deckview .stackhead .kebab").first.click()
    page.locator(".ctxmenu [role=menuitem]", has_text="template").click()
    box = page.locator(".mtgbox-scrim .mtgbox")
    why = box.locator("#cat-tpl-why")
    expect(why).to_contain_text("You have no category templates yet")
    assert why.locator("a").get_attribute("href") == "/lists/templates"
    assert "Each ticked template" not in box.inner_text()


def test_save_anyway_is_left_with_dont_save(go) -> None:
    page = go()
    page.route(EDIT, lambda r: r.fulfill(json=REFUSED))
    page.route("**/api/v1/proposals/*/reject", lambda r: r.fulfill(json={"ok": True}))
    _menu(page, "Cultivate").locator(".step").last.click()
    box = page.locator(".mtgbox-scrim .mtgbox", has_text="Save anyway?")
    box.wait_for()
    assert [t.strip() for t in box.locator(".acts button").all_inner_texts()] == ["Don't save", "Save anyway"]


@pytest.mark.parametrize("width", [360, 1280])
def test_the_mana_value_box_is_a_shared_box_and_names_the_cards_own_value(go, width: int) -> None:
    page = go(width=width)
    _pick(page, _menu(page), "Mana value…")
    box = page.locator(".mtgbox-scrim .mtgbox")
    box.wait_for()
    assert page.locator(".ctxmenu").count() == 0
    assert "Mana value of “Sol Ring”" in box.locator("h2").inner_text()
    assert "The card's own mana value is 1." in box.inner_text()
    field = box.locator("#mv-input")
    expect(field).to_be_focused()
    field.fill("99")
    box.locator(".acts button", has_text="Save").click()
    expect(box).to_contain_text("Enter a whole number from 0 to 15.")
    page.keyboard.press("Escape")
    box.wait_for(state="detached")
    assert page.evaluate("() => document.activeElement.getAttribute('data-card')") == "Sol Ring"


@pytest.mark.parametrize("width", [360, 800, 1280])
@pytest.mark.parametrize("view", ["text", "table"])
def test_a_card_without_a_price_shows_a_dash_that_says_why(go, width: int, view: str) -> None:
    page = go(f"/decks/42?view={view}", width)
    price = page.locator(".deckview .row[data-card='Sol Ring'] .price").first
    assert price.is_visible() and price.inner_text().strip() == "–"
    assert price.locator("[role=img]").get_attribute("aria-label") == "Not priced yet"


@pytest.mark.parametrize("width", [360, 600, 1280])
def test_a_message_with_a_button_keeps_it_at_the_bottom_right(go, width: int) -> None:
    page = go(width=width)
    page.route(EDIT, lambda r: r.fulfill(status=500, json={"error": "archidekt", "message": BUSY}))
    _menu(page, "Cultivate").locator(".step").last.click()
    toast = page.locator(".deck-toast.error")
    toast.locator("button", has_text="Try again").wait_for()
    spot = toast.evaluate(
        "(t) => { const b = [...t.querySelectorAll('.acts button')].pop().getBoundingClientRect(),"
        " m = t.querySelector('.msg').getBoundingClientRect(), r = t.getBoundingClientRect();"
        " return { wide: m.width / r.width, right: r.right - b.right, under: b.top >= m.bottom - 1"
        " || Math.abs((b.top + b.bottom) / 2 - (m.top + m.bottom) / 2) < 14 }; }"
    )
    assert spot["right"] <= 60 and spot["under"] and spot["wide"] >= 0.7, spot


def test_rows_of_the_share_box_keep_room_above_and_below_at_double_text(go) -> None:
    page = go(width=360, big=True)
    page.locator(".banner .deckmenu").click()
    page.locator(".ctxmenu [role=menuitem]", has_text="Share").click()
    settled(page)
    rows = page.locator(".mtgbox .sharerow").evaluate_all(
        "(rs) => rs.map(r => { const b = r.getBoundingClientRect(),"
        " t = r.querySelector('.t').getBoundingClientRect(),"
        " s = (r.querySelector('small') || r.querySelector('.t')).getBoundingClientRect();"
        " return Math.min(t.top - b.top, b.bottom - s.bottom); })"
    )
    assert rows and min(rows) >= 6, rows


def test_one_way_of_writing_each_thing(go) -> None:
    page = go()
    assert "without one" not in page.locator(".stats .checks").inner_text()
    open_page(page, page.url.split("/decks/")[0] + "/decks/42/goldfish")
    intro = page.locator(".gf-intro").inner_text()
    assert "First mulligan free" in intro and "first mulligan" not in intro
    open_page(page, page.url.split("/decks/")[0] + "/decks/42/delete")
    box = page.locator("#delete")
    title, words = box.locator("h2"), box.locator("p").first
    colour = "(e) => getComputedStyle(e).color"
    assert title.evaluate(colour) == words.evaluate(colour)
    button = box.locator(".acts button.danger")
    assert button.is_disabled()
    why = page.locator("#" + button.get_attribute("aria-describedby"))
    assert "Type the deck's name to confirm" in why.inner_text()


def test_the_new_category_field_has_a_hint(go) -> None:
    page = go()
    menu = _menu(page)
    menu.locator("[role=menuitem]", has_text="Move to").click()
    menu.locator("[role=menuitem]", has_text="New category…").click()
    field = page.locator(".mtgbox-scrim .mtgbox input[type=text]")
    field.wait_for()
    assert field.get_attribute("placeholder") in ("e.g. Removal", "Removal")


@pytest.mark.parametrize("width", [344, 390, 412, 600, 720, 1280])
def test_the_switches_of_a_new_category_stand_one_a_line_when_three_do_not_fit(go, width: int) -> None:
    page = go(width=width, big=True)
    page.locator(".deckview .stackhead .kebab").first.click()
    page.locator(".ctxmenu [role=menuitem]", has_text="Add category…").click()
    box = page.locator(".mtgbox-scrim .mtgbox")
    box.locator(".ds-sw").wait_for()
    tops = box.locator(".ds-sw label").evaluate_all(
        "(ls) => ls.map(l => Math.round(l.getBoundingClientRect().top))"
    )
    assert len(set(tops)) in (1, 3), tops
    assert len(set(tops)) == 1 or width != 720, tops


@pytest.mark.parametrize("width", [360, 600, 1280])
def test_the_count_on_a_deck_without_a_picture_never_covers_its_letter(go, width: int) -> None:
    page = go("/search?name=a", width)
    page.locator("ul.decklist .thumb").first.wait_for()
    styled(page, "html{font-size:200%}")
    quiet(page)
    seen = page.evaluate(
        """() => [...document.querySelectorAll('ul.decklist.grid .thumb')].map(t => {
          t.classList.add('noart'); t.style.backgroundImage = '';
          const badge = t.querySelector('.views'), letter = t.querySelector('.ini');
          if (!badge || !letter) return null;
          const range = document.createRange(); range.selectNodeContents(letter);
          const b = badge.getBoundingClientRect(), l = range.getBoundingClientRect();
          return {badge: b.bottom, top: l.top + l.height / 8, foot: l.bottom - l.height / 5,
            end: t.getBoundingClientRect().bottom - 15};
        }).filter(Boolean)"""
    )
    assert seen, "no deck tile with a count"
    for tile in seen:
        assert tile["top"] >= tile["badge"] - 1 and tile["foot"] <= tile["end"] + 1, tile


@pytest.mark.parametrize("width", [360, 412])
def test_the_set_of_a_text_row_never_lies_over_its_mana_cost(go, width: int) -> None:
    page = go(width=width, big=True)
    assert page.locator(".deckview .row > .mc > *").count()
    over = page.evaluate(
        """() => [...document.querySelectorAll('.deckview .row')].filter(r => {
          const rect = e => { const g = document.createRange(); g.selectNodeContents(e);
            return g.getBoundingClientRect(); };
          const cost = r.querySelector(':scope > .mc'), set = r.querySelector(':scope > .set');
          if (!cost || !set || !cost.children.length) return false;
          const a = rect(cost), b = rect(set);
          return a.right > b.left + 1 && b.right > a.left + 1 && a.bottom > b.top + 1 && b.bottom > a.top + 1;
        }).map(r => r.dataset.card)"""
    )
    assert over == []


@pytest.mark.parametrize(("width", "height"), [(1280, 800), (1280, 720), (1680, 1050), (1920, 1080)])
def test_use_this_printing_is_in_sight_at_double_text(go, width: int, height: int) -> None:
    page = go(width=width, big=True)
    resize(page, {"width": width, "height": height})
    _pick(page, _menu(page), "Printings")
    page.locator(".printpick.open .pptile").first.wait_for()
    use = page.locator(".printpick .ppacts button", has_text="Use this printing")
    expect(use).to_be_visible()
    settled(page)
    box = use.bounding_box()
    assert box and box["y"] + box["height"] <= height, box


def test_the_fields_of_other_decks_and_owners_keep_their_words(go) -> None:
    page = go("/decks/42/compare")
    assert page.locator("#cmp-with").get_attribute("placeholder") == "Archidekt link or deck ID"


def test_a_checked_list_leaves_its_field_two_lines_high(go) -> None:
    page = go()
    page.locator(".toolbar .addways").click()
    page.locator(".ctxmenu [role=menuitem]", has_text="Paste").click()
    page.locator("#batch-text").fill("2 Sol Ring\n1 Cultivate")
    font = page.locator("#batch-text").evaluate("e => getComputedStyle(e).fontFamily")
    page.locator(".mtgbox .acts button:visible").last.click()
    page.locator(".batchlist li").first.wait_for()
    after = page.locator("#batch-text")
    assert after.bounding_box()["height"] <= 80
    assert after.evaluate("e => getComputedStyle(e).fontFamily") == font


def test_a_new_change_says_it_is_saving_while_a_failure_is_unread(go) -> None:
    page = go()
    page.route(EDIT, lambda r: r.fulfill(status=500, json={"error": "archidekt", "message": BUSY}))
    _menu(page, "Cultivate").locator(".step").last.click()
    said = page.locator(".deck-toast.error .msg")
    said.wait_for()
    page.unroute(EDIT)
    page.route(EDIT, lambda r: None)
    page.evaluate("() => document.querySelector('.ctxmenu')?.remove()")
    _menu(page, "Explore").locator(".step").last.click()
    expect(said).to_contain_text("Saving Explore")
    expect(said).to_contain_text("Cultivate")


def _failed(page) -> None:
    page.route(EDIT, lambda r: r.fulfill(status=500, json={"error": "archidekt", "message": BUSY}))
    _menu(page, "Cultivate").locator(".step").last.click()
    page.locator(".deck-toast.error .msg").wait_for()
    page.unroute(EDIT)
    page.evaluate("() => document.querySelector('.ctxmenu')?.remove()")


def test_dont_save_leaves_only_the_unread_failure_standing(go) -> None:
    page = go()
    _failed(page)
    page.route(EDIT, lambda r: r.fulfill(json=REFUSED))
    page.route("**/api/v1/proposals/*/reject", lambda r: r.fulfill(json={"ok": True}))
    _menu(page, "Explore").locator(".step").last.click()
    page.locator(".mtgbox-scrim .mtgbox .acts button", has_text="Don't save").click()
    said = page.locator(".deck-toast.error .msg")
    expect(said).not_to_contain_text("Saving Explore")
    expect(said).to_contain_text("Cultivate")


def test_a_note_that_passes_never_stays_with_the_unread_failure(go) -> None:
    page = go()
    _failed(page)
    late = {"ok": True, "applied": True, "stale": True, "rows": [], "note": ""}
    page.route(EDIT, lambda r: r.fulfill(json={**late, "stale": not r.request.post_data_json.get("refresh")}))
    _menu(page, "Explore").locator(".step").last.click()
    said = page.locator(".deck-toast.error .msg")
    expect(said).to_contain_text("Refreshing")
    expect(said).not_to_contain_text("Refreshing", timeout=9000)
    expect(said).to_contain_text("Cultivate")


@pytest.mark.parametrize("width", [1280, 1680])
def test_the_list_of_printings_keeps_its_height_whatever_the_preview_holds(go, width: int) -> None:
    page = go(width=width, big=True)
    _pick(page, _menu(page), "Printings")
    page.locator(".printpick.open .pptile").first.wait_for()
    settled(page)
    before, small, tall = page.evaluate(
        """() => { const list = document.querySelector('.printpick .ppscroll');
          const pv = document.querySelector('.printpick .pppreview'), out = [list.offsetHeight];
          for (const h of ['40px', '1500px']) {
            pv.replaceChildren(Object.assign(document.createElement('div'), {style: 'height:' + h}));
            out.push(list.offsetHeight); }
          return out; }"""
    )
    assert before == small == tall and before >= 300, (before, small, tall)


def test_dont_save_on_one_change_keeps_the_note_of_the_next(go) -> None:
    page = go()
    _failed(page)
    held: list = []
    page.route(EDIT, lambda r: held.append(r))
    page.route("**/api/v1/proposals/*/reject", lambda r: r.fulfill(json={"ok": True}))
    said = page.locator(".deck-toast.error .msg")
    for name in ("Explore", "Sol Ring"):
        _menu(page, name).locator(".step").last.click()
        page.keyboard.press("Escape")
        settled(page)
    poll(page, lambda: len(held) > 0)
    held[0].fulfill(json=REFUSED)
    page.locator(".mtgbox-scrim .mtgbox .acts button", has_text="Don't save").click()
    poll(page, lambda: len(held) > 1)
    expect(said).to_contain_text("Saving Sol Ring")
    expect(said).not_to_contain_text("Saving Explore")


def test_compare_never_denies_the_change_it_lists(go) -> None:
    page = go("/decks/42/compare?with=50")
    said = page.locator("main").inner_text()
    assert "Basic lands" in said and "Only basic lands have a different count." in said
    assert "No card has a different count." not in said


def test_a_copy_button_gets_its_own_words_back(go) -> None:
    page = go()
    page.evaluate(
        """() => document.querySelector('main').insertAdjacentHTML('afterbegin',
          "<button type='button' class='copybtn' id='t-b' data-copy='t-c'><span class='label'>"
          + "<span class='a'>Copy a request</span><span class='b' hidden>Copy request</span></span></button>"
          + "<textarea id='t-c'>x</textarea><span id='t-c-status'></span>")"""
    )
    button = page.locator("#t-b")
    before = button.inner_html()
    button.click()
    expect(button).to_be_disabled()
    expect(button).to_be_enabled()
    assert button.inner_html() == before


def _switch_lines(page, where: str) -> dict:
    return page.locator(where).first.evaluate(
        """f => { const lines = () => new Set([...f.querySelectorAll('label')].map(l =>
            Math.round(l.getBoundingClientRect().top))).size;
          const shown = lines(), width = f.style.width;
          f.style.flexDirection = 'row'; f.style.columnGap = innerWidth < 600 ? '.75rem' : '1rem';
          f.style.width = (f.clientWidth - 8) + 'px';
          const roomy = lines() === 1; f.removeAttribute('style'); return {shown, roomy}; }"""
    )


@pytest.mark.parametrize("width", [390, 412, 420, 440, 884, 904, 924, 948])
def test_the_switches_of_a_category_share_a_line_or_have_one_each(go, width: int) -> None:
    page = go("/decks/42/settings", width=width)
    if width > 600:
        styled(page, "html{font-size:28px}")
        quiet(page)
    for where in (".ds .ds-cats .ds-sw", ".ds form.catnew .ds-sw"):
        seen = _switch_lines(page, where)
        assert seen["shown"] in (1, 3), (where, seen)
        assert not (seen["roomy"] and seen["shown"] == 3), (where, seen)


def test_an_empty_scan_offers_no_backup_copy_and_names_the_line(go) -> None:
    page = go()
    page.route(
        "**/scan/api/resolve",
        lambda r: r.fulfill(
            json={"ok": True, "changes": [], "cards": [{"quantity": 1, "input": {}, "card": None}]}
        ),
    )
    page.locator(".toolbar .addways").click()
    page.locator("[role=menu]:visible [role=menuitem]", has_text="Paste a list").click()
    box = page.locator(".mtgbox.batchbox")
    box.locator("textarea").fill("1 Zzz")
    box.get_by_role("button", name="Check the list").click()
    line = box.locator(".batchlist li.miss .nm")
    line.wait_for()
    assert line.inner_text() == "A line without a readable name"
    tick = box.locator(".batchbackup")
    assert tick.count() and not tick.is_visible()


def test_the_template_box_has_one_name_and_one_word_for_switches(go) -> None:
    page = go("/decks/42/settings?templates=1")
    box = page.locator("#tplbox")
    title, words = box.locator("h2").inner_text(), box.inner_text()
    assert title == "Add from a template" and "flags" not in words
    deck_page = (ROOT / "deck.js").read_text(encoding="utf-8")
    assert '"Add from a template"' in deck_page and "name and flags" not in deck_page


def test_a_custom_cards_empty_picture_keeps_its_edge_clear(go) -> None:
    page = go(width=412, big=True)
    page.evaluate(
        """() => window.MtgCardView.open({name: 'Spirit Token Pile',
          type: 'Token Creature', custom: true}, [])"""
    )
    place = page.locator(".cardview .pane > .ph")
    place.wait_for()
    quiet(page)
    room = place.evaluate(
        """p => { const o = p.getBoundingClientRect();
          const k = [...p.children].map(e => e.getBoundingClientRect());
          return [Math.min(...k.map(r => r.top)) - o.top, o.bottom - Math.max(...k.map(r => r.bottom))]; }"""
    )
    assert min(room) >= 12, room


def test_a_deck_or_package_number_is_called_id_in_capitals() -> None:
    words = (ROOT / "deckextras.js").read_text(encoding="utf-8")
    assert "link or ID" in words and not re.search(r"\bor id\b|contest's id\b", words)


def test_a_saving_message_keeps_the_number_with_its_word(go) -> None:
    page = go()
    menu = _menu(page)
    page.route(EDIT, lambda r: None)
    menu.locator(".qtyrow .step").last.click()
    page.keyboard.press("Escape")
    note = page.locator(".deck-toast .msg", has_text="copies")
    note.wait_for()
    assert re.search(r"\d\u00a0copies", note.evaluate("e => e.textContent")), note.inner_text()


@pytest.mark.parametrize(("width", "big"), [(560, False), (600, False), (673, True), (1104, True)])
def test_every_label_of_the_four_tiles_has_one_line(go, width: int, big: bool) -> None:
    page = go(width=width, big=big)
    lines = page.locator(".panel.stats .tile > span").evaluate_all(
        """es => es.map(e => { const g = document.createRange(); g.selectNodeContents(e);
          return new Set([...g.getClientRects()].map(c => Math.round(c.top))).size; })"""
    )
    assert len(lines) == 4 and set(lines) == {1}, lines


@pytest.mark.parametrize("big", [False, True])
@pytest.mark.parametrize("asked", ["watch", "save"])
def test_every_choice_in_a_message_is_a_whole_button(go, asked: str, big: bool) -> None:
    page = go(width=412, big=big)
    if asked == "watch":
        page.route(
            "**/watchlist/api/watch",
            lambda r: r.fulfill(
                json={"ok": True, "watch": {"name": "Sol Ring", "created": True, "watch_id": "w1"}}
            ),
        )
        _pick(page, _menu(page), "Watch this card")
        words = ["Open the watchlist", "Undo"]
    else:
        _menu(page, "Cultivate").locator(".step").last.click()
        words = ["Undo", "History"]
    acts = page.locator(".deck-toast .acts")
    expect(acts.locator("button, a")).to_have_text(words)
    settled(page)
    seen = acts.locator("button, a").evaluate_all(
        "(a) => a.map((e) => [e.classList.contains('btn'), e.getBoundingClientRect().height])"
    )
    assert all(button and tall >= 43.5 for button, tall in seen), seen
