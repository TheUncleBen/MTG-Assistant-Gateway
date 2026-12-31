from __future__ import annotations

import copy
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import pytest

from .test_cardsearch_browser import _chromium
from .test_deck_menu_browser import PNG
from .test_printing_picker_browser import Server
from .waits import expect, frame, open_page, settled, sized

pytest.importorskip("playwright")


LONG_GROUP = "Enchantmentsandartifactsofthewintergarden"
BOX = """e => { const r = e.getBoundingClientRect();
  return {x: r.left, y: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height}; }"""
WHOLE_WORDS = """sel => { const bad = [];
  for (const e of document.querySelectorAll(sel)) {
    const walk = document.createTreeWalker(e, NodeFilter.SHOW_TEXT);
    let n;
    while ((n = walk.nextNode())) {
      for (const m of n.textContent.matchAll(/[A-Za-z]+/g)) {
        const range = document.createRange();
        range.setStart(n, m.index); range.setEnd(n, m.index + m[0].length);
        if (range.getClientRects().length > 1) bad.push(m[0]);
      }
    }
  }
  return bad; }"""


def box(page: Any, selector: str) -> dict[str, float]:
    return page.locator(selector).first.evaluate(BOX)


def seed(s: Server) -> None:
    ark = s.ark
    for row in ark.decks[42]["cards"]:
        oracle = row["card"]["oracleCard"]
        if oracle["name"] == "Aesi, Tyrant of Gyre Strait":
            oracle["legalities"] = {"commander": "legal", "legacy": "legal", "vintage": "legal"}
    for row in ark.decks[42]["cards"]:
        if row["card"]["oracleCard"]["name"] == "Cultivate":
            row["categories"] = ["Ramp"]
    long = copy.deepcopy(ark.decks[42])
    long.update(id=44, name="Copy of - " + "Asmoranomardicadaistinaculdacar" * 2)
    long["categories"].append({"name": LONG_GROUP, "isPremier": False, "includedInDeck": True})
    long["cards"][1]["categories"] = [LONG_GROUP]
    ark.decks[44] = long
    ark.users["alice"]["decks"].append(44)


def opener(chromium: Any, s: Server, sid: str) -> Callable[..., Any]:
    @contextmanager
    def at(
        path: str,
        width: int,
        *,
        zoom: int = 100,
        height: int = 860,
        touch: bool = False,
        scripts: bool = True,
    ) -> Iterator[Any]:
        ctx = chromium.new_context(
            viewport={"width": width, "height": height},
            service_workers="block",
            has_touch=touch,
            is_mobile=touch,
            java_script_enabled=scripts,
        )
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": s.base}])
        ctx.route("https://cards.scryfall.io/**", lambda r: r.fulfill(content_type="image/png", body=PNG))
        if zoom != 100:
            ctx.add_init_script(
                "addEventListener('DOMContentLoaded', () => "
                f"document.documentElement.style.setProperty('font-size', '{zoom * 0.14}px', 'important'))"
            )
        page = ctx.new_page()
        try:
            open_page(page, f"{s.base}{path}")
            if zoom != 100 and not scripts:
                page.evaluate(sized(f"document.documentElement.style.fontSize = '{zoom * 0.14}px'"))
            if scripts:
                settled(page)
                frame(page)
            yield page
        finally:
            ctx.close()

    return at


@pytest.fixture(scope="module")
def chromium() -> Iterator[Any]:
    from playwright.sync_api import sync_playwright

    path = _chromium()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=path, args=["--no-sandbox"])
        yield browser
        browser.close()


@pytest.fixture(scope="module")
def at(chromium: Any, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Callable[..., Any]]:
    s = Server(tmp_path_factory.mktemp("vd04"))
    seed(s)
    s.start()
    try:
        sid = s.sign_in_and_link()
        yield opener(chromium, s, sid)
    finally:
        s.stop()


FAN = """() => { const c = [...document.querySelectorAll('.deckview.stacks .cards')]
  .find(x => x.children.length > 2); return c.dataset.probe = 'x'; }"""


@pytest.mark.parametrize(("touch", "width"), [(False, 1280), (True, 1024)], ids=["pointer", "touch"])
def test_a_stack_fans_under_a_pointer_that_hovers_and_never_under_a_finger(
    at: Callable[..., Any], touch: bool, width: int
) -> None:
    with at("/decks/42?view=stacks", width, touch=touch) as page:
        page.evaluate(FAN)
        first = page.locator("[data-probe] > .c").first
        first.scroll_into_view_if_needed()
        first.hover(position={"x": 40, "y": 12})
        assert first.evaluate("e => e.matches(':hover')")
        settled(page)
        moved = page.locator("[data-probe] > .c").nth(1).evaluate("e => getComputedStyle(e).transform")
        assert (moved == "none") is touch, moved


def test_a_dragged_row_is_outlined_and_never_faded_which_would_lay_the_columns_out_again(
    at: Callable[..., Any],
) -> None:
    with at("/decks/42?view=text", 1280) as page:
        row = page.locator(".deckview .row[data-card='Cultivate']").first
        row.scroll_into_view_if_needed()
        at_box = row.bounding_box()
        page.mouse.move(at_box["x"] + 30, at_box["y"] + at_box["height"] / 2)
        page.mouse.down()
        page.mouse.move(at_box["x"] + 60, at_box["y"] + 40, steps=8)
        dragged = page.locator(".deckview .row.dragging")
        expect(dragged).to_have_count(1)
        seen = dragged.evaluate("e => [getComputedStyle(e).opacity, getComputedStyle(e).outlineStyle]")
        page.mouse.up()
        assert seen == ["1", "dashed"]


def _viewer(page: Any) -> None:
    page.locator(".deckview .row[data-card='Aesi, Tyrant of Gyre Strait']").first.click()
    page.wait_for_selector(".cardview.open")
    settled(page)


@pytest.mark.parametrize(
    ("width", "height", "zoom"),
    [(1366, 560, 100), (884, 560, 200)],
    ids=["laptop", "fold-large-text"],
)
def test_the_card_viewer_and_its_close_button_start_below_the_top_bar(
    at: Callable[..., Any], width: int, height: int, zoom: int
) -> None:
    with at("/decks/42?view=text", width, height=height, zoom=zoom) as page:
        _viewer(page)
        bar = box(page, ".topbar")
        assert box(page, ".cardview .box")["y"] >= bar["b"]
        assert box(page, ".cardview .close")["y"] >= bar["b"]


def test_the_phone_card_sheet_ends_above_the_bottom_tab_bar(at: Callable[..., Any]) -> None:
    with at("/decks/42?view=text", 390, touch=True) as page:
        _viewer(page)
        tabs, sheet = box(page, ".tabbar"), box(page, ".cardview .box")
        assert tabs["h"] > 0 and sheet["b"] <= tabs["y"] + 1, (sheet, tabs)


@pytest.mark.parametrize("touch", [False, True], ids=["pointer", "touch"])
def test_a_legal_formats_chip_is_only_as_tall_as_its_line(at: Callable[..., Any], touch: bool) -> None:
    with at("/decks/42?view=text", 390 if touch else 1280, touch=touch) as page:
        _viewer(page)
        chip = page.locator(".cardview .legal .chips > *").first
        line = chip.evaluate("e => parseFloat(getComputedStyle(e).lineHeight)")
        assert chip.evaluate(BOX)["h"] <= line + 6


CONTEXT = """(c, p) => c.dispatchEvent(new MouseEvent('contextmenu',
  {bubbles: true, cancelable: true, clientX: p[0], clientY: p[1]}))"""


def _menu(page: Any, name: str, spot: list[float] | None = None) -> None:
    card = page.locator(f".deckview .row[data-card='{name}']").first
    card.scroll_into_view_if_needed()
    at_box = card.bounding_box()
    card.evaluate(CONTEXT, spot or [at_box["x"] + 20, at_box["y"] + 5])
    page.locator(".ctxmenu[role=menu]").wait_for()
    settled(page)


def test_a_menu_name_too_long_beside_the_count_takes_the_line_with_the_count_under_it(
    at: Callable[..., Any],
) -> None:
    with at("/decks/42?view=text", 390, zoom=200, touch=True) as page:
        _menu(page, "Aesi, Tyrant of Gyre Strait")
        row = page.locator(".ctxmenu .headrow")
        expect(row).to_have_class("headrow wide-word")
        name, count = box(page, ".ctxmenu .headrow .head"), box(page, ".ctxmenu .headrow .qtyrow")
        whole = row.evaluate(BOX)
        assert count["y"] >= name["b"] - 1 and name["w"] >= whole["w"] - 24, (name, count, whole)
        padding = row.evaluate(
            "e => parseFloat(getComputedStyle(e).paddingRight)"
            " + parseFloat(getComputedStyle(e.querySelector('.qtyrow')).marginRight)"
        )
        assert abs(whole["r"] - padding - count["r"]) <= 1, (count, whole)


ON_TOP = """sel => { const e = document.querySelector(sel), r = e.getBoundingClientRect();
  const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
  return e === hit || e.contains(hit); }"""


def test_a_failed_saves_note_lies_above_the_card_viewer_so_it_can_be_closed(
    at: Callable[..., Any],
) -> None:
    with at("/decks/42?view=text", 1280) as page:
        page.route(
            "**/api/v1/decks/42/edit",
            lambda r: r.fulfill(status=502, content_type="application/json", body='{"error": "no"}'),
        )
        _viewer(page)
        page.locator(".cardview .qtyctl button").last.click()
        expect(page.locator(".deck-toast.error")).to_have_count(1)
        settled(page)
        assert page.evaluate(ON_TOP, ".deck-toast.error .close")


def test_a_saves_question_lies_above_the_card_viewer_so_it_can_be_answered(
    at: Callable[..., Any],
) -> None:
    with at("/decks/42?view=text", 1280) as page:
        page.route(
            "**/api/v1/decks/42/edit",
            lambda r: r.fulfill(
                content_type="application/json",
                body='{"ok": true, "needs_confirm": true, "proposal_id": "p1", "why": "Sure?", "version": 1}',
            ),
        )
        _viewer(page)
        page.locator(".cardview .qtyctl button").last.click()
        ok = page.locator(".mtgbox button", has_text="Save anyway")
        expect(ok).to_have_count(1)
        settled(page)
        assert page.evaluate(ON_TOP, ".mtgbox-scrim button.danger")


def _failed_note(page: Any) -> None:
    page.route(
        "**/api/v1/decks/42/edit",
        lambda r: r.fulfill(status=502, content_type="application/json", body='{"error": "no"}'),
    )
    _menu(page, "Cultivate")
    page.locator(".ctxmenu .qtyrow .step").nth(1).click()
    expect(page.locator(".deck-toast.error")).to_have_count(1)
    page.keyboard.press("Escape")
    expect(page.locator(".ctxmenu")).to_have_count(0)


def test_a_note_that_was_there_before_the_card_menu_opened_goes_under_it(
    at: Callable[..., Any],
) -> None:
    with at("/decks/42?view=text", 1280) as page:
        _failed_note(page)
        note = box(page, ".deck-toast")
        spot = {"x": note["x"] + note["w"] / 2, "y": note["y"] + note["h"] / 2}
        assert page.evaluate(ON_TOP, ".deck-toast .msg")
        _menu(page, "Cultivate", [spot["x"], spot["y"]])
        menu = box(page, ".ctxmenu")
        x, y = max(note["x"], menu["x"]) + 6, max(note["y"], menu["y"]) + 6
        assert x < min(note["r"], menu["r"]) and y < min(note["b"], menu["b"]), (note, menu)
        assert page.evaluate("p => !!document.elementFromPoint(p[0], p[1]).closest('.ctxmenu')", [x, y])


def test_with_a_phones_card_menu_open_the_note_moves_to_the_top_clear_of_the_menus_rows(
    at: Callable[..., Any],
) -> None:
    with at("/decks/42?view=text", 390, touch=True) as page:
        _menu(page, "Cultivate")
        page.locator(".ctxmenu .qtyrow .step").nth(1).click()
        expect(page.locator(".deck-toast .acts button", has_text="Undo")).to_have_count(1)
        expect(page.locator(".ctxmenu")).to_have_count(1)
        settled(page)
        assert page.evaluate(ON_TOP, ".deck-toast .acts button")
        note = box(page, ".deck-toast")
        head, count = box(page, ".ctxmenu .headrow .head"), box(page, ".ctxmenu .qtyrow")
        assert note["b"] <= min(head["y"], count["y"]) + 1, (note, head, count)


@pytest.mark.parametrize("width", [700, 1024, 1366, 1920])
def test_grid_cards_keep_a_readable_width_with_as_many_a_row_as_the_window_fits(
    at: Callable[..., Any], width: int
) -> None:
    with at("/decks/42?view=grid", width) as page:
        seen = page.evaluate(
            "() => [...document.querySelectorAll('.deckview.grid .cards')].map(g => ({"
            " room: g.clientWidth, gap: parseFloat(getComputedStyle(g).columnGap),"
            " cols: getComputedStyle(g).gridTemplateColumns.split(' ').map(parseFloat)}))"
        )
        assert seen
        for grid in seen:
            assert 170 <= min(grid["cols"]) and max(grid["cols"]) <= 230, grid
            assert (grid["room"] + grid["gap"]) // (170 + grid["gap"]) == len(grid["cols"]), grid


@pytest.mark.parametrize("zoom", [150, 175, 200])
def test_on_a_phone_stacks_go_one_a_row_before_large_text_breaks_a_heading_word(
    at: Callable[..., Any], zoom: int
) -> None:
    with at("/decks/42?view=stacks", 390, zoom=zoom, touch=True) as page:
        assert page.evaluate(WHOLE_WORDS, ".deckview.stacks .stackhead h2") == []


def test_on_a_phone_stacks_stand_two_a_row_at_the_normal_text_size(at: Callable[..., Any]) -> None:
    with at("/decks/42?view=stacks", 390, touch=True) as page:
        lefts = page.evaluate(
            "() => [...document.querySelectorAll('.deckview.stacks .stack')].map(s => s.offsetLeft)"
        )
        assert len(set(lefts)) == 2


def test_a_stack_never_widens_its_column_and_pushes_its_menu_button_off_the_screen(
    at: Callable[..., Any],
) -> None:
    with at("/decks/44?view=stacks", 360, touch=True) as page:
        heading = page.locator(".deckview.stacks .stackhead h2", has_text=LONG_GROUP[:12])
        expect(heading).to_have_count(1)
        edges = page.evaluate(
            "() => [...document.querySelectorAll('.deckview.stacks .stackhead .kebab')]"
            ".map(e => e.getBoundingClientRect().right)"
        )
        assert edges and max(edges) <= 360, edges


def _picker(page: Any) -> None:
    _menu(page, "Sol Ring")
    page.locator(".ctxmenu [role=menuitem]", has_text="Printings").click()
    page.locator(".printpick.open").wait_for()
    settled(page)


@pytest.mark.parametrize(
    ("width", "height", "zoom"),
    [(1366, 860, 100), (884, 700, 200)],
    ids=["laptop", "fold-large-text"],
)
def test_the_print_picker_starts_below_the_top_bar(
    at: Callable[..., Any], width: int, height: int, zoom: int
) -> None:
    with at("/decks/42?view=text", width, height=height, zoom=zoom) as page:
        _picker(page)
        assert box(page, ".printpick .ppbox")["y"] >= box(page, ".topbar")["b"]


def test_on_a_phone_at_large_text_the_pickers_heading_word_stays_whole_beside_its_close_button(
    at: Callable[..., Any],
) -> None:
    with at("/decks/42?view=text", 280, zoom=200) as page:
        _picker(page)
        head = page.locator(".printpick .pphead h2")
        assert page.evaluate(WHOLE_WORDS, ".printpick .pphead h2") == []
        size = head.evaluate("e => parseFloat(getComputedStyle(e).fontSize)")
        assert size >= 28 - 0.5, size
        assert head.evaluate(BOX)["r"] <= box(page, ".printpick .close")["x"] + 1
