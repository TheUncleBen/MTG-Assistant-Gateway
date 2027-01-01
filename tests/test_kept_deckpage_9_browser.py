from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator

import pytest

from .test_cardview_browser import PNG
from .test_printing_picker_browser import Server
from .test_scan_browser import _chromium_path
from .ui_matrix import FOLD_UA
from .waits import open_page, settled, sized

pytest.importorskip("playwright")

LONG_TEXT = (
    "Flying, lifelink\n"
    "Whenever another nontoken creature you control dies, return that card to its owner's hand at "
    "the beginning of the next end step."
)
LEGAL = "commander,legacy,modern,oathbreaker,pioneer,vintage,historic,timeless,duel,gladiator"

BOX = """e => { const r = e.getBoundingClientRect();
  return {x: r.left, y: r.top, w: r.width, h: r.height, r: r.right, b: r.bottom}; }"""

WORDS = """e => { const out = [];
  const walk = document.createTreeWalker(e, NodeFilter.SHOW_TEXT);
  let n;
  while ((n = walk.nextNode())) {
    for (const m of n.textContent.matchAll(/[A-Za-z0-9]+/g)) {
      const range = document.createRange();
      range.setStart(n, m.index); range.setEnd(n, m.index + m[0].length);
      out.push([m[0], new Set([...range.getClientRects()].map(r => Math.round(r.top))).size]);
    }
  }
  return out; }"""

CONTRAST = """e => {
  const rgb = c => c.match(/[\\d.]+/g).map(Number);
  const lum = c => rgb(c).slice(0, 3).map(v => v / 255)
    .map(v => v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4))
    .reduce((s, v, i) => s + v * [0.2126, 0.7152, 0.0722][i], 0);
  let face = e;
  while (face.parentElement && rgb(getComputedStyle(face).backgroundColor)[3] === 0) {
    face = face.parentElement;
  }
  const a = lum(getComputedStyle(e).color), b = lum(getComputedStyle(face).backgroundColor);
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05); }"""


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Server, str, str]]:
    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    server = Server(tmp_path_factory.mktemp("viewer"))
    server.start()
    try:
        yield server, server.sign_in_and_link(), exe
    finally:
        server.stop()


@pytest.fixture(scope="module")
def chromium(site) -> Iterator[object]:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=site[2], args=["--no-sandbox"])
        yield browser
        browser.close()


@pytest.fixture
def visit(site, chromium) -> Iterator[Callable]:
    server, sid, _ = site
    opened = []

    def go(width: int, *, path: str = "/decks/42", touch: bool = True, root: float = 0, height: int = 900):
        kw = {"has_touch": True, "is_mobile": True, "user_agent": FOLD_UA} if touch else {}
        ctx = chromium.new_context(viewport={"width": width, "height": height}, service_workers="block", **kw)
        opened.append(ctx)
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        ctx.route(
            re.compile(r"https://cards\.scryfall\.io/.*"),
            lambda route: route.fulfill(status=200, content_type="image/png", body=PNG),
        )
        ctx.route(
            re.compile(r".*/cards/api/rulings.*"),
            lambda route: route.fulfill(
                status=200, content_type="application/json", body=json.dumps({"ok": True, "rulings": []})
            ),
        )
        page = ctx.new_page()
        open_page(page, server.base + path)
        if root:
            page.evaluate(
                sized(
                    "px => document.documentElement.style.setProperty('font-size', px + 'px', 'important')"
                ),
                root,
            )
            page.evaluate("() => window.dispatchEvent(new Event('resize'))")
            settled(page)
        return page

    yield go
    for ctx in opened:
        ctx.close()


def viewer(page, name: str = ""):
    card = page.locator(".deckview .row[data-card], .deckview .c[data-card]").first
    card.evaluate(
        "(r, [t, l]) => { r.setAttribute('data-text', t); r.setAttribute('data-legal', l);"
        " r.setAttribute('data-finish', 'foil'); r.setAttribute('data-artist', 'Ada Quill'); }",
        [LONG_TEXT, LEGAL],
    )
    if name:
        card.evaluate("(r, n) => r.setAttribute('data-card', n)", name)
    card.click()
    page.locator(".cardview.open").wait_for(timeout=5000)
    settled(page)
    return page.locator(".cardview")


def box(page, sel: str) -> dict:
    return page.locator(sel).first.evaluate(BOX)


def boxes(page, sel: str) -> list[dict]:
    return [b for b in (e.evaluate(BOX) for e in page.locator(sel).all()) if b["w"] and b["h"]]


ROWS = ".cardview .more > :is(a, button), .cardview .acts > :is(a, button)"


@pytest.mark.parametrize(("width", "touch"), [(1280, False), (390, True)], ids=["desktop", "phone"])
def test_the_viewers_actions_are_rows_of_one_list_each_48_px_high_and_not_bordered_buttons(
    visit, width: int, touch: bool
) -> None:
    page = visit(width, touch=touch)
    viewer(page)
    assert len(boxes(page, ROWS)) >= 4
    shown = [row for row in page.locator(ROWS).all() if row.is_visible()]
    for at, row in enumerate(shown):
        seen = row.evaluate(
            "e => { const s = getComputedStyle(e), g = e.parentElement; return {"
            " sides: [s.borderLeftWidth, s.borderRightWidth, s.borderBottomWidth],"
            " round: s.borderTopLeftRadius, h: e.getBoundingClientRect().height,"
            " w: e.getBoundingClientRect().width, group: g.clientWidth,"
            " edge: getComputedStyle(g).borderTopWidth, text: e.textContent}; }"
        )
        assert seen["sides"] == ["0px", "0px", "0px"], seen
        assert at in (0, len(shown) - 1) or seen["round"] == "0px", seen
        assert abs(seen["w"] - seen["group"]) <= 1 and seen["edge"] == "1px", seen
        assert seen["h"] >= 47.9, seen


def test_the_copy_stepper_is_44_by_44_for_a_mouse_too(visit) -> None:
    page = visit(1280, touch=False)
    viewer(page)
    steps = boxes(page, ".cardview .acts .qtyctl button")
    assert len(steps) == 2
    assert all(b["w"] >= 43.9 and b["h"] >= 43.9 for b in steps), steps


def test_the_copy_stepper_moves_whole_to_the_next_line_and_is_never_cut_at_large_text(visit) -> None:
    page = visit(360, root=28)
    viewer(page)
    ctl = page.locator(".cardview .acts .qtyctl")
    ctl.scroll_into_view_if_needed()
    group, inside = box(page, ".cardview .acts"), boxes(page, ".cardview .acts .qtyctl .ui-step > *")
    assert len(inside) == 3
    assert all(b["x"] >= group["x"] - 1 and b["r"] <= group["r"] + 1 for b in inside), (inside, group)
    middles = [b["y"] + b["h"] / 2 for b in inside]
    assert max(middles) - min(middles) <= 2, inside
    assert min(b["y"] for b in inside) >= box(page, ".cardview .acts .qtyctl")["y"] + 20, inside


def test_the_chevron_of_an_opened_row_turns(visit) -> None:
    page = visit(390)
    viewer(page)
    chevron = "e => getComputedStyle(e, '::after').transform"
    row = page.locator(".cardview .more > .cv-disc[aria-controls='cardview-rulings']")
    closed = row.evaluate(chevron)
    row.click()
    page.locator("#cardview-rulings").wait_for(state="visible", timeout=5000)
    settled(page)
    assert row.get_attribute("aria-expanded") == "true"
    assert row.evaluate(chevron) != closed


def test_the_red_remove_row_stays_readable_while_it_is_hovered(visit) -> None:
    page = visit(1280, touch=False)
    viewer(page)
    remove = page.locator(".cardview .acts .btn-outline-danger")
    remove.hover()
    settled(page)
    assert remove.evaluate("e => e.matches(':hover')")
    assert remove.evaluate(CONTRAST) >= 4.5


def test_at_large_text_the_printing_goes_under_its_label_in_whole_words(visit) -> None:
    page = visit(360, root=28)
    viewer(page)
    label, value = box(page, ".cardview .printrow .lbl"), box(page, ".cardview .printrow .val")
    assert value["y"] >= label["b"] - 1, (label, value)
    words = page.locator(".cardview .printrow .val").evaluate(WORDS)
    assert words and all(lines == 1 for _, lines in words), words


def test_a_wide_enough_sheet_puts_the_marks_and_card_text_beside_the_picture(visit) -> None:
    page = visit(680)
    viewer(page)
    pane, name = box(page, ".cardview .pane"), box(page, ".cardview .head")
    for sel in (".cardview .pv-marks", ".cardview .cardtext"):
        got = box(page, sel)
        assert got["x"] >= pane["r"] - 1 and got["y"] >= name["b"] - 1, (sel, got, pane, name)
    assert box(page, ".cardview .cardtext")["y"] < pane["b"], pane
    assert box(page, ".cardview .printrow")["x"] <= pane["x"] + 1


def test_a_sheet_that_stacks_never_also_goes_beside_and_squeezes_the_picture_away(visit) -> None:
    page = visit(600, root=17.5)
    viewer(page)
    pane, text = box(page, ".cardview .pane"), box(page, ".cardview .cardtext")
    assert pane["w"] >= 100, pane
    beside = text["x"] >= pane["r"] and text["w"] >= pane["w"]
    assert text["y"] >= pane["b"] - 1 or beside, (pane, text)


@pytest.mark.parametrize(("width", "touch"), [(720, True), (800, True)], ids=["fold-720", "fold-800"])
def test_a_mid_width_viewer_at_large_text_stacks_so_the_text_stays_inside(
    visit, width: int, touch: bool
) -> None:
    page = visit(width, touch=touch, root=28)
    viewer(page)
    sheet, pane = box(page, ".cardview .box"), box(page, ".cardview .pane")
    head, text = box(page, ".cardview .head"), box(page, ".cardview .cardtext")
    assert head["b"] <= pane["y"] + 1 and pane["b"] <= text["y"] + 1, (head, pane, text)
    assert box(page, ".cardview .info")["r"] <= sheet["r"] + 1


def test_stacked_legalities_take_the_full_width_under_their_label(visit) -> None:
    page = visit(390, root=28)
    viewer(page)
    facts, legal = box(page, ".cardview .facts"), box(page, ".cardview .facts dd.legal")
    label = page.locator(".cardview .facts dt", has_text="Legal in").evaluate(BOX)
    beside = legal["x"] >= label["x"] + label["w"]
    assert beside or (legal["y"] >= label["b"] - 1 and legal["x"] <= facts["x"] + 1), (label, legal)
    assert legal["r"] >= facts["r"] - 1, (facts, legal)


def test_on_a_phone_large_text_grows_the_words_and_not_the_picture(visit) -> None:
    widths = []
    for root in (14, 28):
        page = visit(390, root=root)
        viewer(page)
        widths.append(box(page, ".cardview .pane")["w"])
    assert abs(widths[0] - widths[1]) <= 2, widths


def test_a_stacked_viewer_starts_the_name_at_the_left_and_ends_with_close_at_the_right(visit) -> None:
    page = visit(390, root=28)
    viewer(page, "Opt")
    head = box(page, ".cardview .head")
    name = page.locator(".cardview .head h3").evaluate(
        "e => { const r = document.createRange(); r.selectNodeContents(e);"
        " const all = [...r.getClientRects()]; return Math.min(...all.map(x => x.left)); }"
    )
    close = box(page, ".cardview .close")
    assert name <= head["x"] + 2, (name, head)
    assert close["r"] >= head["r"] - 2 and close["y"] <= head["y"] + 2, (close, head)


def test_the_deck_grid_keeps_its_columns_at_large_text_so_pictures_keep_their_size(visit) -> None:
    seen = []
    for root in (14, 28):
        page = visit(390, path="/decks/42?view=grid", root=root)
        cards = max(
            (
                stack.evaluate(
                    "u => [...u.children].map(li => { const r = li.getBoundingClientRect();"
                    " return [Math.round(r.left), Math.round(r.width)]; })"
                )
                for stack in page.locator(".deckview.grid .cards").all()
            ),
            key=len,
        )
        seen.append((len({x for x, _ in cards}), cards[0][1]))
    assert seen[0][0] == 2 and seen[1][0] == 2, seen
    assert seen[1][1] >= seen[0][1] * 0.9, seen


def test_the_stats_buttons_that_pick_out_cards_are_44_px_on_a_touch_screen(visit) -> None:
    page = visit(390)
    for sel in (".stats .rowbtn", ".curvebox .curveaxis button.mv"):
        got = boxes(page, sel)
        assert got and all(b["h"] >= 43.9 for b in got), (sel, got)
    page.locator(".curvebox .statctl button", has_text="Type").click()
    legend = boxes(page, ".curvebox .slegend button")
    assert legend and all(b["h"] >= 43.9 for b in legend), legend


def test_each_curve_axis_button_stays_44_px_wide_at_small_text(visit) -> None:
    page = visit(390, root=12)
    got = boxes(page, ".curvebox .curveaxis .mv")
    assert len(got) == 8
    assert all(b["w"] >= 43.9 for b in got), got
    assert page.evaluate("() => document.documentElement.scrollWidth") <= 390
