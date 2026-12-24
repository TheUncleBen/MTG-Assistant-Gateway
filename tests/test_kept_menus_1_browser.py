from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Iterator
from urllib.parse import parse_qs

import pytest

from mtg_gateway import mana, ui

from .test_editor_browser import PNG
from .test_history_page import store_report
from .test_menus_browser import _seed_rows, _server
from .test_scan_browser import _chromium_path
from .test_suggest_browser import Server
from .test_text_zoom_browser import TEXT_200
from .waits import expect, frame, history_step, open_page, page_ready, poll, settled

pytest.importorskip("playwright")

LONG_WORD = "Supercalifragilisticexpialidocioussorceries"
CHECKED = "() => [...document.querySelectorAll('.pr-table input[name=pick]:checked')].map(p => p.value)"
MENU_ITEMS = ".ctxmenu[role=menu] [role=menuitem]"


@pytest.fixture(scope="module")
def site(tmp_path_factory) -> Iterator[tuple[Server, str]]:
    s = _server(tmp_path_factory.mktemp("kept_vb03c"))
    try:
        ark = s.ark
        ark.decks[202]["cards"] = ark.decks[202]["cards"][4:]
        for cid, name, premier in ((7001, "Legends", True), (7002, "Ramp", False)):
            ark.decks[201]["categories"].append(
                {"id": cid, "name": name, "isPremier": premier, "includedInDeck": True}
            )
        ark.decks[201]["cards"][-1]["categories"] = ["Ramp"]
        ark.folders["alice"].append({"id": 506, "name": LONG_WORD, "private": False, "parent": 502})
        sid = _seed_rows(s)
        decks = s.app.state.gateway.decks
        asyncio.run(decks.propose("user-1", "42", [{"action": "remove", "card_name": "Sol Ring"}]))
        asyncio.run(decks.propose_action("user-1", "delete_deck", deck_id="202"))
        yield s, sid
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


@pytest.fixture
def visit(site, browser) -> Iterator:
    s, sid = site
    made: list = []
    errors: list[str] = []

    def go(path: str, *, width: int = 1280):
        ctx = browser.new_context(viewport={"width": width, "height": 800}, reduced_motion="reduce")
        made.append(ctx)
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": s.base}])
        ctx.route(
            re.compile(r"https://cards\.scryfall\.io/.*"),
            lambda r: r.fulfill(status=200, content_type="image/png", body=PNG),
        )
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        open_page(page, f"{s.base}{path}")
        return page

    yield go
    for ctx in made:
        ctx.close()
    assert errors == []


def _deck_box(page, item: str):
    page.locator("[data-deck-id='42'] button.kebab, [data-deck-id='42'] a.kebab").first.click()
    page.locator(MENU_ITEMS, has_text=item).click()
    box = page.locator(".mtgbox[role=dialog]:not([hidden])")
    expect(box).to_be_visible()
    return box


def test_load_more_never_repeats_the_day_heading_the_list_already_ends_under(visit, site) -> None:
    s, _ = site
    noon = int(time.time()) // 86400 * 86400 - 43200
    for i in range(40):
        store_report(s.db, "user-1", f"rep_more_{i}", taken_at=noon)
    page = visit("/history")
    rows = page.locator(".hy-table .tr:not(.th):not(.daygroup):not(.group)")
    first = rows.count()
    more = page.locator(".loadmore [data-load-more]")
    with page.expect_response(lambda r: "offset" in r.url or "page" in r.url) as got:
        more.click()
    assert "daygroup" in got.value.text()
    expect(rows.nth(first)).to_be_attached()
    heads = [t.split("·")[0].strip() for t in page.locator(".hy-table .daygroup").all_inner_texts()]
    assert len(heads) == len(set(heads)), heads


@pytest.mark.parametrize(
    "symbol", ["1000000", "CHAOS", "10"], ids=["a-long-number", "a-long-word", "two-digits"]
)
def test_a_symbol_drawn_by_the_script_is_cut_to_the_same_text_as_the_servers(visit, symbol: str) -> None:
    page = visit("/decks/42")
    server = re.search(r"<b>([^<]*)</b>", mana.pip_html(symbol)).group(1)
    assert page.evaluate("(s) => window.MtgMana.pip(s, false).textContent", symbol) == server


def test_large_text_indents_the_folder_tree_by_a_little_and_a_long_name_stays_inside(visit) -> None:
    page = visit("/decks?folder=503", width=320)
    page.evaluate(TEXT_200)
    page.evaluate("() => { document.documentElement.style.fontSize = '200%'; }")
    box = _deck_box(page, "Move to folder…")
    tree = box.locator(".tree")
    deep = tree.locator("label", has_text=LONG_WORD)
    expect(deep).to_be_visible()
    settled(page)
    left = "(e) => parseFloat(getComputedStyle(e).paddingLeft)"
    top = tree.locator("label", has_text="Commander").evaluate(left)
    step = (deep.evaluate(left) - top) / 2
    assert 0 < step <= 18.5
    out = tree.evaluate(
        "(t) => { const edge = t.closest('.mtgbox').getBoundingClientRect().right;"
        " return [...t.querySelectorAll('label')].filter((l) => { const r = document.createRange();"
        " r.selectNodeContents(l); return [...r.getClientRects()].some((c) => c.right > edge + 1)"
        " || l.scrollWidth > l.clientWidth + 1; }).map((l) => l.textContent); }"
    )
    assert out == []


def test_a_card_opened_from_its_menu_waits_for_the_menus_back_step(visit) -> None:
    page = visit("/decks/42/compare?with=202", width=390)
    name = page.locator("button.cardlink[data-card]").first
    name.click(button="right")
    expect(page.locator(".ctxmenu")).to_be_visible()
    page.evaluate("() => { window.__back = history.back.bind(history); history.back = () => {}; }")
    opened = page.evaluate(
        "() => { [...document.querySelectorAll('.ctxmenu [role=menuitem]')]"
        ".find((b) => b.textContent.trim() === 'Open card').click();"
        " return !!document.querySelector('.cardview.open'); }"
    )
    assert opened is False
    history_step(page, "() => window.__back()")
    expect(page.locator(".cardview.open")).to_be_visible()


def test_a_page_with_its_own_use_for_a_card_name_handles_the_press_first(visit) -> None:
    page = visit("/decks/42/compare?with=202")
    with page.expect_response("**/cards/api/text*") as answered:
        page.locator("button.cardlink[data-card]").first.click()
    answered.value.finished()
    view = page.locator(".cardview.open")
    expect(view).to_be_visible()
    frame(page)
    settled(page)
    expect(view.get_by_role("link", name="Search cards")).to_have_count(0)


def test_a_rows_reject_asks_about_that_row_alone_and_puts_the_checks_back_on_keep(visit) -> None:
    page = visit("/proposals")
    checked_row = page.locator(".pr-table .tr", has_text="Arcane Signet").first
    other = page.locator(".pr-table .tr", has_text="Sol Ring").first
    mine = checked_row.locator("input[name=pick]")
    theirs = other.locator("input[name=pick]").get_attribute("value")
    mine.check()
    other.locator("a.kebab").click()
    page.locator(MENU_ITEMS, has_text="Reject").click()
    expect(page.locator(".mtgbox-scrim")).to_be_visible()
    assert page.evaluate(CHECKED) == [theirs]
    page.keyboard.press("Escape")
    page.wait_for_function(
        "(v) => [...document.querySelectorAll('.pr-table input[name=pick]:checked')]"
        ".map((p) => p.value).join() === v",
        arg=mine.get_attribute("value"),
    )


def test_a_rows_apply_keeps_its_row_checked_while_the_confirm_box_is_still_coming(visit) -> None:
    page = visit("/proposals")
    held: list = []
    page.route("**/proposals/select", lambda r: held.append(r))
    checked_row = page.locator(".pr-table .tr", has_text="Arcane Signet").first
    other = page.locator(".pr-table .tr", has_text="Sol Ring").first
    theirs = other.locator("input[name=pick]").get_attribute("value")
    checked_row.locator("input[name=pick]").check()
    other.locator("a.kebab").click()
    with page.expect_request("**/proposals/select") as sent:
        page.locator(MENU_ITEMS, has_text="Apply").click()
    assert parse_qs(sent.value.post_data)["pick"] == [theirs]
    page.evaluate("() => document.body.appendChild(document.createElement('div'))")
    frame(page)
    assert page.evaluate(CHECKED) == [theirs]
    held[0].abort()


def test_a_deck_delete_is_never_offered_apply_from_the_list(visit) -> None:
    page = visit("/proposals")
    rows = page.locator(".pr-table .tr:has(input[name=pick])")
    delete = rows.filter(has=page.locator("input[data-risk=destructive]")).first
    delete.locator("a.kebab").click()
    items = [t.strip() for t in page.locator(MENU_ITEMS).all_inner_texts()]
    assert "Reject" in items and "Review" in items and "Apply" not in items
    page.keyboard.press("Escape")
    expect(page.locator(".ctxmenu")).to_have_count(0)
    rows.filter(has_text="Arcane Signet").first.locator("a.kebab").click()
    expect(page.locator(MENU_ITEMS, has_text="Apply")).to_have_count(1)


def test_history_offers_delete_only_for_a_report_or_a_snapshot(visit) -> None:
    page = visit("/history")
    rows = page.locator(".hy-table .tr:not(.th):not(.daygroup):not(.group)")
    seen: set[tuple[bool, bool]] = set()
    for i in range(rows.count()):
        row = rows.nth(i)
        link = row.locator(".act a[href*='open=']")
        if not link.count():
            continue
        deletable = bool(re.search(r"[?&]open=[sr]-", link.first.get_attribute("href")))
        if (deletable, deletable) in seen:
            continue
        row.locator(".title").click(button="right")
        expect(page.locator(".ctxmenu")).to_be_visible()
        offered = page.locator(MENU_ITEMS, has_text="Delete…").count() == 1
        assert offered is deletable, link.first.get_attribute("href")
        seen.add((deletable, offered))
        page.keyboard.press("Escape")
        expect(page.locator(".ctxmenu")).to_have_count(0)
    assert seen == {(True, True), (False, False)}


def test_a_row_that_is_opened_by_a_link_gets_its_menu_button_outside_it_on_the_first_line(visit) -> None:
    page = visit("/history", width=390)
    name = "A row with a long name that needs more than one line on a phone " * 2
    row = (
        "<div class='tr' id='linked'><span class='title'><span class='t'>"
        + name
        + "</span></span>"
        + ui.open_link("/history?open=c-1", "Open")
        + "</div>"
    )
    page.evaluate(
        "(html) => { document.querySelector('.hy-table').insertAdjacentHTML('afterbegin', html);"
        " document.dispatchEvent(new CustomEvent('rows:loaded', {bubbles: true})); }",
        row,
    )
    made = page.locator("#linked")
    expect(made.locator(".kebab")).to_have_count(1)
    expect(made.locator("a .kebab")).to_have_count(0)
    first_line, button = made.evaluate(
        "(r) => { const g = document.createRange(); g.selectNodeContents(r.querySelector('.t'));"
        " const a = g.getClientRects()[0], k = r.querySelector('.kebab').getBoundingClientRect();"
        " return [[a.top, a.bottom], [k.top, k.bottom]]; }"
    )
    assert button[0] < first_line[1] and button[1] > first_line[0]
    at = page.url
    made.locator(".kebab").click()
    expect(page.locator(".ctxmenu")).to_be_visible()
    assert page.url == at


def test_moving_a_deleted_categorys_cards_to_the_commander_still_asks_the_gateway(visit, site) -> None:
    s, _ = site
    page = visit("/decks/201/settings")
    page.locator("button.del[data-name='Ramp']").click()
    box = page.locator(".mtgbox[role=dialog]:not([hidden])")
    box.locator("select").select_option("Legends")
    with page.expect_navigation():
        box.locator(".acts button.danger").click()
    page_ready(page)
    assert "Ramp" in [c["name"] for c in s.ark.decks[201]["categories"]]
    expect(page.locator("main")).to_contain_text("commander")


def test_a_rows_confirmed_reject_leaves_the_checks_alone_while_the_page_leaves(visit) -> None:
    page = visit("/proposals")
    sent: list[str] = []
    page.route(
        "**/*",
        lambda r: (
            (sent.append(r.request.post_data), r.fulfill(status=204))
            if r.request.method == "POST"
            else r.fallback()
        ),
    )
    other = page.locator(".pr-table .tr", has_text="Sol Ring").first
    theirs = other.locator("input[name=pick]").get_attribute("value")
    page.locator(".pr-table .tr", has_text="Arcane Signet").first.locator("input[name=pick]").check()
    other.locator("a.kebab").click()
    page.locator(MENU_ITEMS, has_text="Reject").click()
    box = page.locator(".mtgbox-scrim")
    expect(box).to_be_visible()
    box.get_by_role("button", name=re.compile("^Reject")).click()
    poll(page, lambda: len(sent) == 1)
    page.evaluate("() => document.querySelector('.mtgbox-scrim').remove()")
    frame(page)
    assert page.evaluate(CHECKED) == [theirs]
    assert parse_qs(sent[-1])["pick"] == [theirs]
