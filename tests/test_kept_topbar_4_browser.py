from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from .test_alerts_center_browser import _exe
from .waits import expect, frame, open_page, resize, sized

pytest.importorskip("playwright")

STATIC = Path(__file__).resolve().parents[1] / "src" / "mtg_gateway" / "static"
ORIGIN = "http://fit.test"

BASE = (
    "body{margin:0;font:1rem monospace}h1,h2{margin:0;padding:0}"
    ".sr-only{position:absolute;width:1px;height:1px;overflow:hidden;white-space:nowrap}"
    "button{display:inline-flex;justify-content:center;align-items:center;width:160px;margin:0;"
    "padding:0 10px;border:0;gap:0;font:inherit}"
    "button svg{width:16px;height:16px;flex:none}button span{text-align:left}"
    "svg text{font-family:monospace}"
)

COUNT_HEADINGS = """window.__measured = 0;
const real = Element.prototype.getClientRects;
Element.prototype.getClientRects = function () {
  if (this.tagName === 'H2') window.__measured++;
  return real.call(this);
};"""

GAPS = """b => {
  const box = b.getBoundingClientRect(), seen = [b.querySelector('svg').getBoundingClientRect()];
  const walk = document.createTreeWalker(b, NodeFilter.SHOW_TEXT);
  let t;
  while ((t = walk.nextNode())) {
    if (t.parentElement.closest('.sr-only') || !t.textContent.trim()) continue;
    const range = document.createRange(); range.selectNodeContents(t);
    seen.push(...range.getClientRects());
  }
  return [Math.min(...seen.map(r => r.left)) - box.left, box.right - Math.max(...seen.map(r => r.right))];
}"""

LINES = """e => {
  const walk = document.createTreeWalker(e, NodeFilter.SHOW_TEXT), tops = new Set();
  let t;
  while ((t = walk.nextNode())) {
    const range = document.createRange(); range.selectNodeContents(t);
    for (const r of range.getClientRects()) if (r.width) tops.add(Math.round(r.top));
  }
  return tops.size;
}"""


def icon_button(label: str, ident: str = "b", style: str = "", span: str = "") -> str:
    return (
        f"<button id='{ident}' style='{style}'><svg viewBox='0 0 16 16'></svg>"
        f"<span style='{span}'>{label}</span></button>"
    )


WRAPPED = "aaaaaaaaa aaaaaaaaa"


@pytest.fixture(scope="module")
def browser() -> Iterator:
    from playwright.sync_api import sync_playwright

    exe = _exe()
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        yield b
        b.close()


@pytest.fixture
def small(browser) -> Iterator:
    made = []

    def make(body: str, css: str = "", *, init: str = "", width: int = 800, cls: str = ""):
        ctx = browser.new_context(viewport={"width": width, "height": 600})
        made.append(ctx)
        html = (
            f"<!doctype html><meta charset='utf-8'><style>{BASE}{css}</style>"
            f"<script src='/static/topbar.js' defer></script><body class='{cls}'>{body}</body>"
        )

        def answer(route) -> None:
            path = route.request.url.removeprefix(ORIGIN)
            if path.startswith("/static/"):
                route.fulfill(content_type="text/javascript", body=(STATIC / path[8:]).read_text())
            else:
                route.fulfill(content_type="text/html", body=html)

        ctx.route(f"{ORIGIN}/**", answer)
        page = ctx.new_page()
        if init:
            page.add_init_script(init)
        open_page(page, f"{ORIGIN}/", idle=False)
        frames(page)
        return page

    try:
        yield make
    finally:
        for ctx in made:
            ctx.close()


def frames(page) -> None:
    for _ in range(3):
        frame(page)


def balanced(page, selector: str) -> bool:
    left, right = page.locator(selector).evaluate(GAPS)
    return abs(left - right) <= 3


def zoom(page, selector: str) -> str:
    return page.locator(selector).evaluate("e => e.style.zoom")


@pytest.mark.parametrize(
    "label",
    [WRAPPED, f"{WRAPPED}<b class='sr-only'> and a much longer spoken name of this very button</b>"],
    ids=["a-wrapped-icon-button-is-centred", "hidden-full-text-draws-nothing-and-is-not-counted"],
)
def test_a_wrapped_icon_buttons_leftover_room_is_split_between_its_sides(small, label: str) -> None:
    page = small(icon_button(label))
    assert page.locator("#b span").evaluate(LINES) >= 2
    assert balanced(page, "#b"), page.locator("#b").evaluate(GAPS)


def test_a_button_laid_out_from_its_start_keeps_its_content_at_the_start(small) -> None:
    page = small(icon_button(WRAPPED, "start", "justify-content:flex-start") + icon_button(WRAPPED, "mid"))
    assert page.locator("#start").evaluate(GAPS)[0] == pytest.approx(10, abs=1)
    assert page.locator("#mid").evaluate(GAPS)[0] > 15


def test_centring_never_takes_a_padding_step_that_wraps_the_label_onto_more_lines(small) -> None:
    page = small(icon_button("aaaaaa aa aaaaaa aa", span="padding-right:30px"))
    assert float(page.locator("#b").evaluate("b => parseFloat(b.style.paddingLeft)")) > 10
    assert page.locator("#b span").evaluate(LINES) == 2


WIDE = "Preconstructeddddddddd"


@pytest.mark.parametrize(
    ("inside", "shrinks"),
    [
        (WIDE, True),
        (f"<span style='display:block;overflow:hidden;text-overflow:ellipsis'>{WIDE}</span>", False),
        (f"{WIDE} <button style='width:40px'>x</button>", False),
    ],
    ids=["a-bare-wide-word-shrinks", "cut-text-is-already-held", "controls-keep-their-full-size"],
)
def test_a_heading_shrinks_only_for_a_word_that_would_break_bare(small, inside: str, shrinks: bool) -> None:
    page = small(f"<h2 style='width:200px;font-size:20px'>{inside}</h2>")
    assert bool(zoom(page, "h2")) is shrinks


def chart(texts: str, width: int = 400, size: int = 16, height: int = 120) -> str:
    return (
        f"<div class='chart' style='font-size:{size}px;margin:100px 0 0 200px'>"
        f"<svg viewBox='0 0 400 {height}' style='width:{width}px;display:block'>{texts}</svg></div>"
    )


def labels(kind: str, items: list[tuple[str, int, int]], anchor: str = "middle") -> str:
    return "".join(
        f"<text class='{kind}' x='{x}' y='{y}' text-anchor='{anchor}'>{word}</text>" for word, x, y in items
    )


DRAWN = """sel => [...document.querySelectorAll(sel)].filter(t => t.getAttribute('display') !== 'none')
  .map(t => { const r = t.getBoundingClientRect();
    return {word: t.textContent, left: r.left, right: r.right, top: r.top, bottom: r.bottom}; })"""


def test_neighbouring_chart_labels_keep_8_px_between_them(small) -> None:
    page = small(chart(labels("x", [(f"T{i}", 30 + 23 * i, 110) for i in range(1, 9)])))
    shown = page.evaluate(DRAWN, "text.x")
    assert len(shown) >= 2
    assert all(b["left"] - a["right"] >= 7.5 for a, b in zip(shown, shown[1:], strict=False)), shown


def test_only_the_label_before_the_last_gives_way_when_just_the_last_two_are_too_near(small) -> None:
    page = small(chart(labels("x", [(f"T{i}", 20 + 30 * (i - 1), 110) for i in range(1, 11)])))
    words = [t["word"] for t in page.evaluate(DRAWN, "text.x")]
    assert words == [f"T{i}" for i in (1, 2, 3, 4, 5, 6, 7, 8, 10)]


AXIS = labels("y", [(f"{100 - 25 * i}%", 30, 20 + 30 * i) for i in range(5)], "end")

SIZES = """() => [...document.querySelectorAll('text')].filter(t => t.getAttribute('display') !== 'none')
  .map(t => parseFloat(getComputedStyle(t).fontSize) * t.getScreenCTM().a)"""


def test_enough_rounds_are_run_that_large_labels_stay_inside_their_chart(small) -> None:
    page = small(chart(AXIS, width=120, size=24, height=200))
    box = page.locator("svg").bounding_box()
    shown = page.evaluate(DRAWN, "text")
    assert shown
    assert all(t["left"] >= box["x"] - 1.5 and t["right"] <= box["x"] + box["width"] + 1.5 for t in shown)


def test_labels_are_the_size_of_the_words_even_when_the_box_never_settles(small) -> None:
    page = small(chart(AXIS, width=72, size=24, height=200))
    sizes = page.evaluate(SIZES)
    assert sizes and all(s == pytest.approx(24, abs=0.5) for s in sizes), sizes


def test_a_y_label_is_left_out_where_the_next_gridlines_label_is_too_near(small) -> None:
    page = small(chart(AXIS, size=32, height=160))
    shown = page.evaluate(DRAWN, "text.y")
    assert shown[0]["word"] == "100%" and shown[-1]["word"] == "0%"
    assert all(b["top"] >= a["top"] + 32 for a, b in zip(shown, shown[1:], strict=False)), shown


def test_every_column_value_is_shown_and_stacked_where_neighbours_lack_room(small) -> None:
    page = small(chart(labels("v", [("12,345", 80 + 40 * i, 80) for i in range(4)])))
    shown = page.evaluate(DRAWN, "text.v")
    assert len(shown) == 4
    for i, a in enumerate(shown):
        for b in shown[i + 1 :]:
            apart = a["right"] <= b["left"] or b["right"] <= a["left"]
            assert apart or a["bottom"] <= b["top"] + 1 or b["bottom"] <= a["top"] + 1, shown


HINT = "<input data-ph='Find a card|Find' placeholder='Find a card by its name' style='width:300px'>"


def test_a_field_resized_later_picks_the_hint_that_fits_it_again(small) -> None:
    page = small(HINT)
    box = page.locator("input")
    expect(box).to_have_attribute("placeholder", "Find a card by its name")
    box.evaluate("i => { i.style.width = '50px'; }")
    expect(box).to_have_attribute("placeholder", "Find")


def test_a_field_added_straight_to_the_page_has_its_fitting_hint_before_the_first_frame(small) -> None:
    page = small("<p>page</p>")
    hint = page.evaluate(
        """async html => {
          document.body.insertAdjacentHTML('beforeend', html);
          await new Promise(done => queueMicrotask(() => requestAnimationFrame(done)));
          return document.querySelector('input').getAttribute('placeholder');
        }""",
        HINT.replace("width:300px", "width:50px"),
    )
    assert hint == "Find"


def test_a_box_drawn_later_is_centred_before_it_can_be_shown_off_centre(small) -> None:
    page = small("<div id='host'></div>")
    left = page.evaluate(
        """async html => {
          document.getElementById('host').insertAdjacentHTML('beforeend', html);
          await new Promise(done => queueMicrotask(() => requestAnimationFrame(done)));
          return document.getElementById('b').style.paddingLeft;
        }""",
        f"<div>{icon_button(WRAPPED)}</div>",
    )
    assert left and float(left.removesuffix("px")) > 10
    assert balanced(page, "#b")


HEADINGS = "<main><h2>Ramp</h2><h2>Removal</h2></main>"


def test_refitting_a_resized_button_does_not_measure_the_rest_of_the_page(small) -> None:
    page = small(f"{HEADINGS}<div>{icon_button(WRAPPED)}</div>", init=COUNT_HEADINGS)
    button = page.locator("#b")
    page.evaluate("() => { window.__measured = 0; }")
    button.evaluate("b => { b.style.width = '150px'; }")
    frames(page)
    assert balanced(page, "#b")
    assert page.evaluate("() => window.__measured") == 0
    resize(page, {"width": 700, "height": 600})
    page.wait_for_function("() => window.__measured > 0")


def test_something_put_on_the_body_is_fitted_alone_without_moving_the_page_under_it(small) -> None:
    page = small(HEADINGS, init=COUNT_HEADINGS)
    page.evaluate(
        "html => { window.__measured = 0; document.body.insertAdjacentHTML('beforeend', html); }",
        f"<div class='menu'>{icon_button(WRAPPED)}</div>",
    )
    frames(page)
    assert balanced(page, "#b")
    assert page.evaluate("() => window.__measured") == 0


def test_a_text_size_changed_in_place_refits_the_headings(small) -> None:
    page = small("<h2 style='width:300px;font-size:1.25rem'>Preconstructed</h2>")
    assert zoom(page, "h2") == ""
    page.evaluate(sized("() => { document.documentElement.style.fontSize = '32px'; }"))
    page.wait_for_function("() => document.querySelector('h2').style.zoom !== ''")


NAV = (
    "<header class='topbar'><div class='wrap'><nav class='site' style='display:flex'>"
    "<a>Decks</a><details class='navmore' style='display:{more}'><summary>More</summary></details>"
    "</nav></div></header>"
)


@pytest.mark.parametrize(
    ("width", "more", "rail"),
    [(1280, "block", True), (1279, "block", False), (1280, "none", False)],
    ids=["folded-places-on-a-desktop-take-the-rail", "a-narrower-window-keeps-more", "nothing-folded"],
)
def test_places_folded_into_more_on_a_desktop_width_move_to_the_rail(
    small, width: int, more: str, rail: bool
) -> None:
    page = small(NAV.format(more=more), width=width)
    assert page.evaluate("() => document.body.classList.contains('navrail')") is rail
