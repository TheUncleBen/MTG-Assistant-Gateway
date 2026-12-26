from __future__ import annotations

import mimetypes
from collections.abc import Callable, Iterator
from typing import Any
from urllib.parse import urlsplit

import pytest

from mtg_gateway import theme
from mtg_gateway.deckpage import GOLDFISH_CSS
from mtg_gateway.home import HOME_CSS, recent_html

from .test_cardsearch_browser import _chromium
from .test_text_zoom_browser import ROOT_200
from .waits import frame, open_page, settled, sized

pytest.importorskip("playwright")

BASE = "http://app.test"
PHONE = {"viewport": {"width": 390, "height": 800}, "has_touch": True, "is_mobile": True}
SMALL = {"viewport": {"width": 320, "height": 700}, "has_touch": True, "is_mobile": True}
DESK = {"viewport": {"width": 1280, "height": 800}}

RECT = """e => { const r = e.getBoundingClientRect();
  return {x: r.x, y: r.y, width: r.width, height: r.height, right: r.right, bottom: r.bottom}; }"""


@pytest.fixture(scope="module")
def browser() -> Iterator[Any]:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        yield b
        b.close()


@pytest.fixture
def show(browser: Any, monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., Any]]:
    monkeypatch.setattr(theme, "WATCHLISTS", True)
    contexts = []

    def go(
        body: str,
        *,
        how: dict[str, Any] = PHONE,
        deck: bool = False,
        scripts: tuple[str, ...] = (),
        script_files: bool = True,
    ) -> Any:
        head = theme.stylesheet_link("deck.css") if deck else ""
        head += "".join(f"<script src='/static/{s}' defer></script>" for s in scripts)
        doc = theme.render(
            "Page",
            body,
            site="Gateway",
            signed_in=True,
            csrf="ab12",
            admin=True,
            head_extra=head,
            current="/decks",
        )
        html = bytes(doc.body).decode()
        ctx = browser.new_context(**how)
        contexts.append(ctx)

        def serve(route: Any) -> None:
            path = urlsplit(route.request.url).path
            name = path.removeprefix("/static/")
            file = theme.STATIC_DIR / name
            if path == "/p":
                route.fulfill(content_type="text/html; charset=utf-8", body=html)
            elif name in theme.STYLESHEETS:
                route.fulfill(content_type="text/css", body=theme.STYLESHEETS[name]())
            elif path.startswith("/static/") and file.is_file() and (script_files or file.suffix != ".js"):
                kind = mimetypes.guess_type(name)[0] or "application/octet-stream"
                route.fulfill(content_type=kind, body=file.read_bytes())
            else:
                route.fulfill(status=404, content_type="application/json", body="{}")

        ctx.route(f"{BASE}/**", serve)
        page = ctx.new_page()
        if script_files:
            open_page(page, f"{BASE}/p", idle=False)
            settled(page)
        else:
            page.goto(f"{BASE}/p", wait_until="domcontentloaded")
            page.wait_for_function(
                "[...document.querySelectorAll('link[rel=stylesheet]')].every(l => l.sheet)"
            )
        return page

    yield go
    for ctx in contexts:
        ctx.close()


def rect(page: Any, selector: str) -> dict[str, float]:
    return page.eval_on_selector(selector, RECT)


def rects(page: Any, selector: str) -> list[dict[str, float]]:
    return page.eval_on_selector_all(selector, f"els => els.map({RECT})")


def css(page: Any, selector: str, prop: str) -> str:
    return page.eval_on_selector(selector, "(e, p) => getComputedStyle(e).getPropertyValue(p)", prop)


def px(page: Any, selector: str, prop: str) -> float:
    return float(css(page, selector, prop).removesuffix("px") or 0)


def text_size(page: Any, size: str) -> None:
    page.evaluate(
        sized("s => document.documentElement.style.setProperty('font-size', s, 'important')"), size
    ) if size else page.evaluate("document.documentElement.style.removeProperty('font-size')")
    frame(page)
    frame(page)
    settled(page)


def big_text(page: Any) -> None:
    page.evaluate(ROOT_200)
    frame(page)
    frame(page)
    settled(page)


def test_homes_recent_decks_never_take_a_third_of_a_320_px_screen_each(show: Any) -> None:
    decks = [{"id": str(n), "name": f"Deck {n}"} for n in range(1, 5)]
    page = show(f"<style>{HOME_CSS}</style><div class='home'>{recent_html(decks, {})}</div>", how=SMALL)
    first, second = rects(page, ".recent > *")[:2]
    assert first["y"] == second["y"]
    assert second["x"] < 320
    assert first["width"] < 320 * 0.6
    assert first["height"] < 700 / 3


def test_every_shortcut_key_starts_its_own_row_and_never_follows_the_previous_words(show: Any) -> None:
    page = show(
        "<p>x</p>", how=DESK, scripts=("layers.js", "box.js", "suggest.js", "sitesearch.js", "topbar.js")
    )
    page.keyboard.press("?")
    page.wait_for_selector(".mtgbox dl.keys")
    settled(page)
    page.eval_on_selector_all(".mtgbox dl.keys dd", "els => els.forEach((e, i) => e.textContent = 'Go')")
    keys = rects(page, ".mtgbox dl.keys dt")
    words = rects(page, ".mtgbox dl.keys dd")
    assert len(keys) > 3
    assert len({round(k["x"]) for k in keys}) == 1
    for word, key in zip(words, keys[1:], strict=False):
        assert key["y"] >= word["bottom"] - 1


def test_a_shortcuts_words_drop_under_the_key_rather_than_be_squeezed_beside_it(show: Any) -> None:
    page = show(
        "<div class='mtgbox' style='width:300px'><dl class='keys'><div><dt><kbd>Esc</kbd>"
        "</dt><dd>Close the open menu or box</dd></div></dl></div>"
    )
    big_text(page)
    row, key, words = rect(page, "dl.keys > div"), rect(page, "dl.keys dt"), rect(page, "dl.keys dd")
    em = px(page, "dl.keys dd", "font-size")
    assert row["width"] - key["width"] < 12 * em
    assert words["y"] >= key["bottom"] - 1
    assert words["width"] >= row["width"] - 1


def test_an_open_top_bar_suggestion_list_is_above_the_sticky_save_bar(show: Any) -> None:
    page = show(
        "<div style='height:600px'></div>"
        "<div class='ui-bar' style='position:fixed;left:0;right:0;bottom:0;height:12rem'>"
        "<button type='button'>Save changes</button></div><div style='height:600px'></div>",
        how={"viewport": {"width": 1280, "height": 300}},
    )
    page.focus("#site-q")
    page.eval_on_selector(
        ".topsearch .suggest-list",
        "u => { for (let n = 0; n < 8; n++) u.appendChild(document.createElement('li')).textContent = 'Card';"
        " u.hidden = false; u.style.display = 'block'; }",
    )
    bar, lst = rect(page, ".ui-bar"), rect(page, ".topsearch .suggest-list")
    x, y = lst["x"] + 20, bar["y"] + 20
    assert bar["x"] < x < bar["right"]
    assert lst["y"] < y < lst["bottom"]
    assert page.evaluate("([x, y]) => !!document.elementFromPoint(x, y).closest('.suggest-list')", [x, y])


@pytest.mark.parametrize("size", ["14px", "28px"])
def test_the_tab_bars_probe_is_as_big_as_the_labels_letters(show: Any, size: str) -> None:
    page = show("<p>x</p>", scripts=("topbar.js",))
    text_size(page, size)
    probe = rect(page, ".tabbar > .lbl-em")
    label = px(page, ".tabbar > a .lbl", "font-size")
    assert probe["width"] == pytest.approx(label, abs=0.5)
    assert probe["height"] == pytest.approx(label, abs=0.5)


def test_the_top_bar_gives_way_to_the_rail_when_only_the_text_grows_and_comes_back(show: Any) -> None:
    page = show("<p>x</p>", how=DESK, scripts=("topbar.js",))
    assert not page.evaluate("document.body.classList.contains('navrail')")
    text_size(page, "28px")
    page.wait_for_function("document.body.classList.contains('navrail')", timeout=4000)
    text_size(page, "")
    page.wait_for_function("!document.body.classList.contains('navrail')", timeout=4000)


def test_at_175_percent_text_the_more_sheet_keeps_within_12_px_of_its_bar(show: Any) -> None:
    page = show("<p>x</p>")
    text_size(page, "24.5px")
    page.click(".tabbar details.more > summary")
    settled(page)
    sheet = rect(page, ".tabbar .menu.sheet")
    assert 800 - 56 - sheet["bottom"] <= 12


def test_a_tab_bar_count_holds_its_digits_under_a_text_only_zoom(show: Any) -> None:
    page = show("<p>x</p>")
    page.eval_on_selector(
        ".tabbar > a",
        sized(
            "a => { const n = document.createElement('span'); n.className = 'nb'; n.textContent = '12';"
            " n.style.fontSize = '24px'; a.appendChild(n); }"
        ),
    )
    frame(page)
    glyphs = page.eval_on_selector(
        ".tabbar .nb",
        "e => { const r = document.createRange(); r.selectNodeContents(e);"
        " return r.getBoundingClientRect().height; }",
    )
    assert rect(page, ".tabbar .nb")["height"] >= glyphs - 0.5


SWITCH = (
    "<div style='display:flex' id='row'><div class='ui-seg'><button type='button' aria-pressed='true'>Grid"
    "</button><button type='button'>List</button></div></div>"
)


def test_a_compact_switch_on_a_phone_keeps_its_own_width_in_a_flex_row(show: Any) -> None:
    page = show(SWITCH)
    parts = sum(r["width"] for r in rects(page, ".ui-seg > button"))
    assert rect(page, ".ui-seg")["width"] == pytest.approx(parts, abs=1)
    assert parts < rect(page, "#row")["width"] / 2


def test_a_switch_too_long_for_its_row_scrolls_in_its_track_and_never_widens_the_page(show: Any) -> None:
    buttons = "".join(f"<button type='button'>Budget number {n}</button>" for n in range(6))
    page = show(f"<div class='ui-seg'>{buttons}</div>", how=SMALL, script_files=False)
    assert len({round(r["y"]) for r in rects(page, ".ui-seg > button")}) == 1
    assert page.evaluate("document.documentElement.scrollWidth") <= 320
    moved = page.eval_on_selector(".ui-seg", "e => { e.scrollLeft = 200; return e.scrollLeft; }")
    assert moved > 0


def test_when_only_a_switchs_letters_double_they_stay_off_its_pills_edges(show: Any) -> None:
    page = show(SWITCH)
    page.eval_on_selector_all(".ui-seg > button", sized("els => els.forEach(e => e.style.fontSize = '28px')"))
    frame(page)
    settled(page)
    room = page.eval_on_selector(
        ".ui-seg > button",
        "e => { const r = document.createRange(); r.selectNodeContents(e);"
        " const t = r.getBoundingClientRect(), b = e.getBoundingClientRect(), s = getComputedStyle(e);"
        " return [t.top - b.top - parseFloat(s.borderTopWidth),"
        " b.bottom - parseFloat(s.borderBottomWidth) - t.bottom, parseFloat(s.fontSize)]; }",
    )
    top, bottom, em = room
    assert top >= 0.2 * em
    assert bottom >= 0.2 * em


def test_from_600_px_a_toolbars_full_width_rule_never_stretches_the_card_size_switch(show: Any) -> None:
    sizes = "".join(f"<button type='button'>{s}</button>" for s in "SML")
    page = show(
        "<div class='toolbar'><div class='views'><div class='field cardsize'>"
        f"<div class='sizeseg'>{sizes}</div></div></div></div>",
        how=DESK,
        deck=True,
    )
    parts = sum(r["width"] for r in rects(page, ".sizeseg > button"))
    assert rect(page, ".sizeseg")["width"] == pytest.approx(parts, abs=1)


def test_fixed_width_hand_columns_share_the_spare_room_at_both_sides(show: Any) -> None:
    cards = "<div>Card</div>" * 20
    page = show(f"<style>{GOLDFISH_CSS}</style><div class='gf-row' id='r'>{cards}</div>", how=DESK)
    row, tiles = rect(page, "#r"), rects(page, "#r > div")
    first = [t for t in tiles if t["y"] == tiles[0]["y"]]
    left, right = first[0]["x"] - row["x"], row["right"] - first[-1]["right"]
    print(row, first, css(page, "#r", "grid-template-columns"), css(page, "#r", "justify-content"))
    assert len(first) < len(tiles)
    assert left > 5
    assert left == pytest.approx(right, abs=2)


def test_a_card_tile_in_a_wide_column_grows_at_most_a_tenth_past_its_size(show: Any) -> None:
    page = show(
        "<div style='width:330px'>"
        "<div class='cardgrid' id='g' style='display:grid;grid-template-columns:1fr'>"
        "<div>Card</div></div></div>",
        how=DESK,
    )
    page.add_style_tag(content="#g{--tile-max:185px}")
    column, tile = rect(page, "#g"), rect(page, "#g > div")
    assert tile["width"] <= 186
    assert tile["x"] - column["x"] == pytest.approx(column["right"] - tile["right"], abs=2)


def test_a_stack_whose_heading_asks_for_more_room_never_runs_past_its_column(show: Any) -> None:
    page = show(
        "<div style='width:160px'><div class='deckview stacks' id='v' style='--head-w:300px;columns:auto'>"
        "<div class='stack'>Lands</div></div></div>",
        how=DESK,
        deck=True,
    )
    assert rect(page, ".stack")["right"] <= rect(page, "#v")["right"] + 0.5


def test_at_card_size_s_a_stacks_name_has_a_line_of_its_own_under_the_menu(show: Any) -> None:
    page = show(
        "<div style='width:200px'><div class='deckview stacks'><div class='stack'>"
        "<div class='stackhead'><h2><span class='title'>Lands</span>"
        "<a class='kebab' href='#'>M</a></h2></div></div></div></div>",
        how=DESK,
        deck=True,
    )
    page.evaluate("document.documentElement.setAttribute('data-card-size', 's')")
    frame(page)
    head, name, menu = rect(page, ".stackhead h2"), rect(page, ".title"), rect(page, ".kebab")
    assert name["y"] >= menu["y"] + menu["height"] / 2
    assert name["width"] == pytest.approx(head["width"], abs=1)
