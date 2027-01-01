from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import pytest

from . import fake_archidekt as FA
from .test_cardsearch_browser import _chromium
from .test_deck_menu_browser import PNG
from .test_lists_page import _seed as seed_lists
from .test_overflow_sweep_browser import CARDS
from .test_overflow_sweep_browser import _seed as seed_site
from .test_suggest_browser import Server
from .waits import frame, open_page, settled, sized

pytest.importorskip("playwright")

LINES = """(e) => {
  const range = document.createRange(); range.selectNodeContents(e);
  const tops = [...range.getClientRects()].filter(r => r.width > 1).map(r => r.top).sort((a, b) => a - b);
  return tops.filter((t, i) => i === 0 || t - tops[i - 1] > 4).length;
}"""
BOX = """e => { const r = e.getBoundingClientRect();
  return {x: r.left, y: r.top, w: r.width, h: r.height, r: r.right, b: r.bottom}; }"""
BOXES = f"(sel) => [...document.querySelectorAll(sel)].filter(e => e.getClientRects().length).map({BOX})"


@pytest.fixture(scope="module")
def chromium() -> Iterator[Any]:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        yield browser
        browser.close()


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Server, str, str]]:
    with pytest.MonkeyPatch.context() as patch:
        for number, name in ((9801, CARDS[-2]), (9802, CARDS[-1])):
            if name.lower() not in FA.CARD_DB:
                patch.setitem(FA.CARD_DB, name.lower(), {"id": number, "oracleCard": {"name": name}})
        server = Server(tmp_path_factory.mktemp("vd06"), watchlists_enabled=True, writes_enabled=True)
        seed_lists(server.ark)
        server.start()
        try:
            sid, pending = seed_site(server)
            yield server, sid, pending
        finally:
            server.stop()


@pytest.fixture(scope="module")
def at(chromium: Any, site: tuple[Server, str, str]) -> Callable[..., Any]:
    server, sid, _pending = site

    @contextmanager
    def go(path: str, width: int, *, zoom: int = 100, theme: str = "light", js: bool = True):
        ctx = chromium.new_context(
            viewport={"width": width, "height": 900},
            color_scheme=theme,
            java_script_enabled=js,
            service_workers="block",
        )
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        ctx.route("https://cards.scryfall.io/**", lambda r: r.fulfill(content_type="image/png", body=PNG))
        if zoom != 100:
            size = f"'font-size', '{zoom * 0.14}px', 'important'"
            ctx.add_init_script(
                "addEventListener('DOMContentLoaded', () => "
                f"document.documentElement.style.setProperty({size}))"
            )
        page = ctx.new_page()
        try:
            open_page(page, server.base + path)
            if not js and zoom != 100:
                page.evaluate(sized("z => document.documentElement.style.fontSize = z + 'px'"), zoom * 0.14)
            settled(page, scripts=js)
            if js:
                frame(page)
            yield page
        finally:
            ctx.close()

    return go


def boxes(page: Any, selector: str) -> list[dict[str, float]]:
    return page.evaluate(BOXES, selector)


def box(page: Any, selector: str) -> dict[str, float]:
    found = boxes(page, selector)
    assert found, selector
    return found[0]


def inner(page: Any, selector: str) -> tuple[float, float]:
    return tuple(
        page.eval_on_selector(
            selector,
            "e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);"
            " return [r.left + parseFloat(s.paddingLeft) + parseFloat(s.borderLeftWidth),"
            " r.right - parseFloat(s.paddingRight) - parseFloat(s.borderRightWidth)]; }",
        )
    )


@pytest.mark.parametrize("path", ["/decks", "/decks?view=list", "/proposals", "/watchlist"])
def test_every_rows_menu_button_is_a_44_px_target_with_a_mouse_too(at: Callable[..., Any], path: str) -> None:
    with at(path, 1280) as page:
        found = boxes(page, "button.kebab, a.kebab, summary.kebab")
        assert found
        assert [b for b in found if b["w"] < 43.5 or b["h"] < 43.5] == []


def test_a_press_and_hold_on_a_deck_tile_has_no_words_to_select(at: Callable[..., Any]) -> None:
    with at("/decks?view=grid", 390) as page:
        chosen = "e => getComputedStyle(e).userSelect"
        assert page.eval_on_selector("ul.decklist .deck .info .name", chosen) == "none"
        assert page.eval_on_selector("ul.decklist .deck", chosen) == "none"
        assert page.eval_on_selector("h1", chosen) != "none"


def test_a_tile_whose_longest_word_needs_the_menus_room_gives_the_name_the_whole_line(
    at: Callable[..., Any],
) -> None:
    with at("/decks?view=grid", 390, zoom=200) as page:
        tile = "ul.decklist.grid .deck.wide-word"
        page.eval_on_selector(
            "ul.decklist.grid .deck .info .name", "e => { e.textContent = 'Brineswallowtidecals deck'; }"
        )
        page.locator(tile).first.wait_for()
        name = box(page, f"{tile} .info .name")
        left, right = inner(page, f"{tile} .info")
        assert abs(name["x"] - left) <= 1 and abs(name["r"] - right) <= 1
        words = page.eval_on_selector(
            f"{tile} .info .name",
            """e => { const out = [];
              const walk = document.createTreeWalker(e, NodeFilter.SHOW_TEXT);
              let node;
              while ((node = walk.nextNode())) for (const m of node.textContent.matchAll(/\\S+/g)) {
                const range = document.createRange();
                range.setStart(node, m.index); range.setEnd(node, m.index + m[0].length);
                out.push([m[0], new Set([...range.getClientRects()].map(r => Math.round(r.top))).size]);
              }
              return out; }""",
        )
        assert words and [w for w, lines in words if lines > 1] == []
        menu = box(page, f"{tile} > .kebab")
        lines = page.eval_on_selector(
            f"{tile} .info .name",
            "e => { const g = document.createRange(); g.selectNodeContents(e);"
            " return [...g.getClientRects()].map(r => ({x: r.left, y: r.top, r: r.right, b: r.bottom})); }",
        )
        assert [t for t in lines if t["r"] > menu["x"] + 1 and t["b"] > menu["y"] + 1] == [], (lines, menu)


@pytest.mark.parametrize("width", [700, 820])
def test_head_actions_that_wrap_at_large_text_fill_their_line_leaving_no_lone_button(
    at: Callable[..., Any], width: int
) -> None:
    with at("/collection", width, zoom=200) as page:
        head = ".ui-head.phead"
        acts = boxes(page, f"{head} > .acts > *")
        title = box(page, f"{head} > h1")
        left, right = inner(page, head)
        assert len(acts) == 2 and min(a["y"] for a in acts) >= title["b"] - 1
        lines = {round(a["y"]) for a in acts}
        for top in lines:
            line = [a for a in acts if round(a["y"]) == top]
            assert abs(min(a["x"] for a in line) - left) <= 1, acts
            assert abs(max(a["r"] for a in line) - right) <= 1, acts


def test_the_title_takes_the_spare_width_so_head_actions_beside_it_are_not_stretched(
    at: Callable[..., Any],
) -> None:
    with at("/decks", 1280) as page:
        head = ".ui-head.phead"
        title = box(page, f"{head} > h1")
        buttons = boxes(page, f"{head} > .acts > *")
        natural = page.eval_on_selector_all(
            f"{head} > .acts > *",
            "es => es.map(e => { const c = e.cloneNode(true); c.style.flex = 'none';"
            " c.style.position = 'absolute'; e.parentNode.appendChild(c);"
            " const w = c.getBoundingClientRect().width; c.remove(); return w; })",
        )
        assert len(buttons) == 3 and len({round(b["y"]) for b in buttons}) == 1
        assert [b["w"] - n for b, n in zip(buttons, natural, strict=True) if b["w"] - n > 2] == []
        assert title["w"] > sum(b["w"] for b in buttons)
    with at("/decks", 700, zoom=200) as page:
        head = ".ui-head.phead"
        left, right = inner(page, head)
        acts = box(page, f"{head} > .acts")
        assert acts["y"] >= box(page, f"{head} > h1")["b"] - 1
        assert abs(acts["x"] - left) <= 1 and abs(acts["r"] - right) <= 1


@pytest.mark.parametrize("width", [640, 700])
def test_a_drop_downs_button_fills_its_grown_box_so_its_menu_lines_up(
    at: Callable[..., Any], width: int
) -> None:
    with at("/collection", width, zoom=200) as page:
        grown = box(page, ".ui-head .acts > details")
        button = box(page, ".ui-head .acts > details > summary")
        assert grown["w"] > 180
        assert abs(button["x"] - grown["x"]) <= 1 and abs(button["r"] - grown["r"]) <= 1


@pytest.mark.parametrize("path", ["/collection/wants", "/lists/custom", "/lists/tags"])
def test_a_heads_only_action_rides_on_the_titles_row_on_a_phone(at: Callable[..., Any], path: str) -> None:
    with at(path, 390) as page:
        head = ".ui-head.bnhead"
        title = box(page, f"{head} > h1")
        acts = boxes(page, f"{head} > .acts > *")
        assert len(acts) == 1
        if acts[0]["y"] < title["b"]:
            assert acts[0]["x"] >= title["r"] - 1 and title["y"] < acts[0]["b"]
            return
        need = page.evaluate(
            """(head) => { const h = document.querySelector(head), g = document.createRange();
              g.selectNodeContents(h.querySelector('h1')); const words = g.getBoundingClientRect().width;
              const b = h.querySelector('.acts > *'); b.style.width = 'max-content'; b.style.flex = 'none';
              return words + b.getBoundingClientRect().width
                + parseFloat(getComputedStyle(h).columnGap); }""",
            head,
        )
        assert need > box(page, head)["w"]
