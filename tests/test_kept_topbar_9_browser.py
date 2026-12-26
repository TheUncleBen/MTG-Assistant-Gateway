from __future__ import annotations

import mimetypes
from collections.abc import Callable, Iterator
from typing import Any
from urllib.parse import urlsplit

import pytest

from mtg_gateway import admin, deckpage, theme

from .test_cardsearch_browser import _chromium
from .waits import frame, open_page, redrawn, resize, settled, sized

pytest.importorskip("playwright")

BASE = "http://app.test"
MONO = "font:16px/1.4 monospace;margin:0;padding:0;overflow-wrap:normal"

LINE_TOPS = """([selector, word]) => {
  const root = document.querySelector(selector);
  const walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const chars = [];
  for (let t; (t = walk.nextNode());)
    for (let i = 0; i < t.nodeValue.length; i++) chars.push([t, i]);
  const text = chars.map(([t, i]) => t.nodeValue[i]).join('')
    .replace(/\\u00a0/g, ' ').replace(/\\u2011/g, '-');
  const at = text.indexOf(word);
  if (at < 0) return null;
  const tops = [];
  for (let k = at; k < at + word.length; k++) {
    const r = document.createRange();
    r.setStart(chars[k][0], chars[k][1]);
    r.setEnd(chars[k][0], chars[k][1] + 1);
    for (const q of r.getClientRects()) if (q.width > 0) tops.push(Math.round(q.top));
  }
  return tops;
}"""


@pytest.fixture(scope="module")
def browser() -> Iterator[Any]:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        yield b
        b.close()


@pytest.fixture
def show(browser: Any) -> Iterator[Callable[..., Any]]:
    contexts: list[Any] = []

    def go(body: str, *, path: str = "/p", width: int = 1000) -> Any:
        answer = theme.render("Page", body, site="Gateway", signed_in=True, csrf="ab12")
        html = bytes(answer.body).decode()
        ctx = browser.new_context(viewport={"width": width, "height": 800})
        contexts.append(ctx)

        def serve(route: Any) -> None:
            asked = urlsplit(route.request.url).path
            if not asked.startswith("/static/"):
                page.posted.append((route.request.method, asked, route.request.post_data))
                route.fulfill(content_type="text/html; charset=utf-8", body=html)
                return
            name = asked[len("/static/") :]
            if name in theme.STYLESHEETS:
                route.fulfill(content_type="text/css", body=theme.STYLESHEETS[name]())
                return
            file = theme.STATIC_DIR / name
            if not file.is_file():
                route.fulfill(status=404, body="")
                return
            kind = mimetypes.guess_type(name)[0] or "application/octet-stream"
            route.fulfill(content_type=kind, body=file.read_bytes())

        ctx.route(f"{BASE}/**", serve)
        page = ctx.new_page()
        page.posted = []
        open_page(page, f"{BASE}{path}")
        drawn(page)
        return page

    yield go
    for ctx in contexts:
        ctx.close()


def drawn(page: Any) -> None:
    for _ in range(3):
        frame(page)


def lines(page: Any, selector: str, word: str) -> int:
    tops = page.evaluate(LINE_TOPS, [selector, word])
    assert tops, word
    return len(set(tops))


def top_of(page: Any, selector: str, word: str) -> int:
    tops = page.evaluate(LINE_TOPS, [selector, word])
    assert tops, word
    return int(tops[0])


def past_the_edge(page: Any, selector: str) -> float:
    return float(
        page.evaluate(
            """s => { const e = document.querySelector(s); const r = document.createRange();
            r.selectNodeContents(e); const edge = e.getBoundingClientRect().right;
            return Math.max(...[...r.getClientRects()].map(q => q.right - edge)); }""",
            selector,
        )
    )


def test_a_box_that_narrows_later_lets_a_glued_pair_wrap_again(show: Any) -> None:
    page = show(f"<p id='p' style='{MONO};width:400px'>123456 categories</p>")
    assert lines(page, "#p", "123456 categories") == 1
    page.evaluate("() => { document.querySelector('#p').style.width = '110px'; }")
    drawn(page)
    assert past_the_edge(page, "#p") <= 0.5
    assert top_of(page, "#p", "categories") > top_of(page, "#p", "123456")


def test_a_pair_wider_than_the_room_on_its_line_goes_back_to_wrapping(show: Any) -> None:
    page = show(
        f"<p id='narrow' style='{MONO};width:110px'>123456 categories</p>"
        f"<p id='wide' style='{MONO};width:400px'>123456 categories</p>"
    )
    assert lines(page, "#wide", "123456 categories") == 1
    assert past_the_edge(page, "#narrow") <= 0.5
    assert lines(page, "#narrow", "123456 categories") == 2


def test_a_flex_item_grown_by_its_glued_pair_is_held_to_the_box_around_it(show: Any) -> None:
    page = show(
        f"<div id='box' style='display:flex;width:110px'><p id='p' style='{MONO}'>123456 categories</p></div>"
    )
    assert past_the_edge(page, "#box") <= 0.5
    assert lines(page, "#p", "123456 categories") == 2


def test_a_dot_in_a_name_row_never_starts_a_line_and_the_name_reads_the_same(show: Any) -> None:
    text = "PLST 1 · Near Mint"
    page = show(
        f"<div data-name='x'><p id='p' style='{MONO}'>{text}</p></div>"
        f"<div id='plain' style='{MONO}'>{text}</div>"
    )
    started = {"p": 0, "plain": 0}
    for width in range(58, 140, 6):
        page.evaluate(
            "w => { for (const i of ['p', 'plain']) document.getElementById(i).style.width = w + 'px'; }",
            width,
        )
        for name in started:
            started[name] += top_of(page, f"#{name}", "·") > top_of(page, f"#{name}", "1")
    assert started["plain"] > 0
    assert started["p"] == 0
    assert page.locator("#p *").count() == 0
    assert page.inner_text("#p").replace("\u00a0", " ") == text


def test_a_dot_after_a_word_too_long_for_its_line_takes_the_last_letter_with_it(
    show: Any,
) -> None:
    word = "Planeswalker_Archivist_of_the_Multiverse"
    assert len(word) == 40
    page = show(
        f"<p id='p' style='{MONO};overflow-wrap:anywhere;width:calc(20ch + 1px)'>by {word} · Jan 1</p>"
    )
    assert lines(page, "#p", word) >= 2
    assert top_of(page, "#p", "·") == top_of(page, "#p", "e · ")


def test_words_held_by_a_dot_wider_than_their_line_wrap_at_their_spaces_again(
    show: Any,
) -> None:
    page = show(f"<p id='p' style='{MONO};width:12ch'>Grandmother · Elf</p>")
    assert past_the_edge(page, "#p") <= 0.5
    assert top_of(page, "#p", "·") > top_of(page, "#p", "Grandmother")


HEAD = f"{MONO};font-size:20px;line-height:1.4"
COUNTED = "<h2 id='h' style='{style}'>Pinned cards <span class='cn'>150</span></h2>"


def count_past(page: Any, box: str) -> float:
    return float(
        page.evaluate(
            "b => document.querySelector('.cn').getBoundingClientRect().right"
            " - document.querySelector(b).getBoundingClientRect().right",
            box,
        )
    )


def test_a_heading_count_never_stands_alone_when_it_fits_with_the_last_word(show: Any) -> None:
    page = show(
        f"<h2 id='h' style='{HEAD};width:14ch;text-wrap:wrap'>Pinned cards "
        "<span class='cn'>0&nbsp;/&nbsp;150</span></h2>"
    )
    assert top_of(page, "#h", "cards") > top_of(page, "#h", "Pinned")
    assert top_of(page, "#h", "150") == top_of(page, "#h", "cards")


def narrow_heading() -> str:
    return f"<div style='{HEAD};width:7ch'>{COUNTED.format(style=HEAD)}</div>"


def test_a_count_joined_to_a_word_takes_its_own_line_where_the_two_are_too_wide(
    show: Any,
) -> None:
    page = show(narrow_heading())
    assert count_past(page, "#h") <= 0.5
    assert top_of(page, "#h", "150") > top_of(page, "#h", "cards")


def test_a_count_is_measured_against_the_box_around_a_heading_that_grows_with_it(
    show: Any,
) -> None:
    page = show(
        f"<div id='box' style='display:flex;{HEAD};width:7ch'>" + COUNTED.format(style=f"{HEAD}") + "</div>"
    )
    assert count_past(page, "#box") <= 0.5


def test_a_text_size_change_without_a_resize_lays_the_lines_out_again(show: Any) -> None:
    page = show(
        "<p id='p' style='font-family:monospace;width:220px;height:40px;margin:0'>"
        "123456 categories</p><p>words that grow with the text</p>"
    )
    assert lines(page, "#p", "123456 categories") == 1
    page.evaluate(sized("() => { document.body.style.fontSize = '32px'; }"))
    drawn(page)
    assert past_the_edge(page, "#p") <= 0.5


def test_opening_a_fold_lays_out_the_text_it_only_then_draws(show: Any) -> None:
    page = show(
        "<style>#panel{display:none} #d[open] ~ #panel{display:block}</style>"
        "<details id='d'><summary>Cards</summary></details>"
        f"<div id='panel'>{narrow_heading()}</div>"
    )
    page.click("#d summary")
    drawn(page)
    assert count_past(page, "#h") <= 0.5


def test_a_short_last_row_of_numbers_ends_on_the_same_column_line(show: Any) -> None:
    cells = "".join(f"<div class='tile'><b>{n}</b><span>cards</span></div>" for n in range(5))
    page = show(f"<div class='tiles' style='width:350px;--cell-min:6.5rem'>{cells}</div>")
    boxes = page.eval_on_selector_all(
        ".tile",
        "es => es.map(e => e.getBoundingClientRect()).map(r => [r.left, r.right, r.top])",
    )
    assert len({round(b[2]) for b in boxes}) == 2
    assert boxes[3][0] == pytest.approx(boxes[0][0], abs=1)
    assert boxes[4][1] == pytest.approx(boxes[2][1], abs=1)
    assert boxes[3][1] - boxes[3][0] > (boxes[0][1] - boxes[0][0]) * 1.5


def test_a_tag_name_in_a_name_row_keeps_whole_at_its_hyphens_where_it_fits(show: Any) -> None:
    page = show(
        f"<div data-name='x'><div class='tagrow' id='p' style='{MONO};width:24ch;text-wrap:wrap'>"
        "aaaaaaaa <span class='t' style='display:inline'>my landfall-and-ramp</span></div></div>"
    )
    assert lines(page, "#p", "landfall-and-ramp") == 1


@pytest.mark.parametrize(
    "button",
    [
        "<a class='btn'>Download the skill</a>",
        "<button type='button'>Download the skill</button>",
        "<span role='button'>Download the skill</span>",
    ],
    ids=["link-drawn-as-a-button", "button", "role-button"],
)
def test_a_button_in_a_step_is_not_glued_as_the_steps_last_words(show: Any, button: str) -> None:
    page = show(f"<ol class='setup'><li id='li'>Then save the file. {button}</li></ol>")
    glued = page.inner_text("#li")
    assert "the\u00a0skill" not in glued
    assert "Download the skill" in glued.replace("\n", " ")


def test_the_width_of_a_steps_last_words_counts_a_bold_word_once(show: Any) -> None:
    page = show(
        "<ol class='setup' style='padding:0'><li id='li' style='"
        f"{MONO};text-wrap:wrap;width:60ch'>Press the button <strong>Allow</strong> now.</li></ol>"
    )
    page.evaluate("() => { document.getElementById('li').style.width = '13ch'; }")
    drawn(page)
    assert top_of(page, "#li", "Allow") == top_of(page, "#li", "now.")


def test_a_steps_last_two_words_are_joined_only_where_the_pair_fits_a_line(show: Any) -> None:
    step = "Open the configuration settings."
    page = show(
        f"<ol class='setup' style='padding:0'><li id='narrow' style='{MONO};"
        f"overflow-wrap:anywhere;width:15ch'>{step}</li>"
        f"<li id='wide' style='{MONO};text-wrap:wrap;width:26ch'>{step}</li></ol>"
    )
    assert top_of(page, "#wide", "configuration") == top_of(page, "#wide", "settings.")
    assert lines(page, "#narrow", "configuration") == 1
    assert lines(page, "#narrow", "settings.") == 1


def test_a_step_is_measured_again_when_the_text_grows_without_a_resize(show: Any) -> None:
    page = show(
        "<ol class='setup' style='padding:0'><li id='li' style='font-family:monospace;"
        "overflow-wrap:anywhere;width:230px'>Open the configuration settings.</li></ol>"
    )
    assert top_of(page, "#li", "configuration") == top_of(page, "#li", "settings.")
    page.evaluate(sized("() => { document.body.style.fontSize = '24px'; }"))
    drawn(page)
    assert lines(page, "#li", "configuration") == 1
    assert lines(page, "#li", "settings.") == 1


LONG = "Ask your assistant to change it"
ROW = "<div id='row' style='display:flex;gap:8px;width:200px'>{}{}</div>"
ACTIONS = ROW.format(
    f"<button type='button' class='btn' id='a'>{LONG}</button>",
    "<button type='button' class='btn' id='b'>Keep</button>",
)


def test_a_button_given_its_own_line_returns_beside_its_neighbour_when_there_is_room(
    show: Any,
) -> None:
    page = show(ACTIONS)
    a, b = (page.locator(i).bounding_box() for i in ("#a", "#b"))
    assert a and b and b["y"] >= a["y"] + a["height"]
    page.evaluate("() => { document.getElementById('row').style.width = '600px'; }")
    drawn(page)
    a, b = (page.locator(i).bounding_box() for i in ("#a", "#b"))
    assert a and b
    assert a["y"] == pytest.approx(b["y"], abs=1)


def test_a_button_that_already_fills_its_row_is_not_given_one(show: Any) -> None:
    page = show(
        "<div id='alone' style='width:200px'><button type='button' class='btn'"
        f" style='width:100%'>{LONG}</button></div>" + ACTIONS
    )
    assert page.locator("#row.has-btn-row").count() == 1
    assert page.locator("#alone .btn-row").count() == 0
    assert page.locator("#alone.has-btn-row").count() == 0


ONELINE = (
    "<form method='post' action='/save'><textarea class='oneline' name='title' id='t'>Old</textarea></form>"
)


def test_enter_in_a_one_line_field_saves_the_form_as_a_text_box_does(show: Any) -> None:
    page = show(ONELINE)
    with page.expect_navigation():
        page.press("#t", "Enter")
    assert ("POST", "/save", "title=Old") in page.posted


def test_a_line_break_pasted_into_a_one_line_field_becomes_a_space(show: Any) -> None:
    page = show(ONELINE)
    page.fill("#t", "Goblins\nand\r\nfriends")
    assert page.input_value("#t") == "Goblins and friends"


def test_the_layer_under_a_sliding_box_stays_where_the_box_lands(show: Any) -> None:
    page = show("<p>page</p>")
    page.evaluate(
        """() => {
          const s = document.createElement('div');
          s.className = 'mtgbox-scrim';
          s.id = 'scrim';
          s.innerHTML = "<div class='mtgbox flow' id='box' style='transform:translate(40px,90px);"
            + "animation:none;transition:none;width:200px;height:100px'>text</div>";
          document.body.appendChild(s);
          document.getElementById('box').classList.add('more-end');
        }"""
    )
    drawn(page)
    layer = page.evaluate(
        "() => { const c = getComputedStyle(document.getElementById('scrim'), '::before');"
        " return [c.display, parseFloat(c.left), parseFloat(c.top),"
        " parseFloat(c.width), parseFloat(c.height)]; }"
    )
    page.evaluate("() => { document.getElementById('box').style.transform = 'none'; }")
    landed = page.locator("#box").bounding_box()
    assert landed and layer[0] == "block"
    assert layer[1:] == pytest.approx([landed["x"], landed["y"], landed["width"], landed["height"]], abs=1)


def test_an_opened_long_text_stays_open_when_it_is_measured_again(show: Any) -> None:
    page = show(
        "<div class='ui-fold' data-fold id='f'>" + "<p>a line</p>" * 40 + "</div>"
        "<button type='button' class='ui-fold-more' aria-controls='f' aria-expanded='false'>"
        "Show more</button>"
    )
    tall = "() => { const f = document.getElementById('f');"
    cut = tall + " return f.scrollHeight - f.clientHeight; }"
    assert page.evaluate(cut) > 100
    page.click(".ui-fold-more")
    resize(page, {"width": 600, "height": 800})
    drawn(page)
    assert page.evaluate(cut) <= 1


def test_a_strip_of_cards_fades_only_at_an_edge_with_more_beyond_it(show: Any) -> None:
    cards = "".join(f"<span style='flex:0 0 120px;height:40px'>deck {n}</span>" for n in range(10))
    page = show(
        "<div class='home'><div class='recent' id='s' style='display:flex;overflow-x:auto;"
        f"width:300px'>{cards}</div></div>"
    )
    mask = (
        "() => { const c = getComputedStyle(document.getElementById('s'));"
        " return c.maskImage !== 'none' ? c.maskImage : c.webkitMaskImage; }"
    )
    at_start = page.evaluate(mask)
    assert "to right" in at_start and "to left" not in at_start
    page.evaluate("() => { document.getElementById('s').scrollLeft = 5000; }")
    drawn(page)
    at_end = page.evaluate(mask)
    assert "to left" in at_end and "to right" not in at_end


def test_a_line_that_never_breaks_fades_at_the_right_while_more_lies_that_way(show: Any) -> None:
    page = show(
        "<div class='ui-tafade' id='w'><textarea id='t' rows='3' style='width:200px'>"
        + "x" * 200
        + "</textarea></div>"
    )
    fade = "() => getComputedStyle(document.getElementById('w'), '::before').content"
    assert page.evaluate(fade) != "none"
    page.evaluate("() => { document.getElementById('t').scrollLeft = 100000; }")
    drawn(page)
    assert page.evaluate(fade) == "none"


def narrow_button(label: str) -> str:
    return (
        "<div style='width:110px'><button type='button' class='btn' style='width:100%'>"
        f"{label}</button></div>"
    )


@pytest.mark.parametrize(
    ("label", "short", "own", "other"),
    [
        ("Test a pasted list", "Test a list", "/reports", "/collection"),
        ("Read the thread on Archidekt", "Read on Archidekt", "/decks/7", "/reports"),
        (
            "Download the skill (ZIP)",
            "Download skill (ZIP)",
            "/install?for=skill",
            "/install?for=chatgpt",
        ),
    ],
)
def test_a_short_label_is_used_only_on_the_page_it_was_approved_for(
    show: Any, label: str, short: str, own: str, other: str
) -> None:
    assert show(narrow_button(label), path=own).locator(".sw-s").all_inner_texts() == [short]
    elsewhere = show(narrow_button(label), path=other)
    assert elsewhere.locator(".sw-s").count() == 0


def test_where_the_short_label_shows_it_names_the_button_and_the_full_text_is_its_title(show: Any) -> None:
    page = show(narrow_button("Test a pasted list"), path="/reports")
    assert page.locator(".sw-s").inner_text() == "Test a list"
    assert (
        page.get_by_role("button", name="Test a list", exact=True).get_attribute("title")
        == "Test a pasted list"
    )


def test_a_tile_inside_a_panel_draws_no_edge_of_its_own(show: Any) -> None:
    tile = "<div class='tile' id='{}'><b>4</b></div>"
    page = show(f"<div class='panel'>{tile.format('in')}</div>{tile.format('out')}")
    edge = "i => getComputedStyle(document.getElementById(i)).borderTopColor"
    assert page.evaluate(edge, "out") != "rgba(0, 0, 0, 0)"
    assert page.evaluate(edge, "in") == "rgba(0, 0, 0, 0)"


def test_a_bars_count_such_as_7_plus_never_breaks_over_two_lines(show: Any) -> None:
    page = show(
        "<div class='bars'><div class='bar' style='width:8px;flex:none'>"
        "<b id='n' style='overflow-wrap:anywhere'>7+</b><i></i><span>7+</span></div></div>"
    )
    assert lines(page, "#n", "7+") == 1


def test_four_numbers_never_leave_one_alone_on_a_second_row(show: Any) -> None:
    cells = "".join(f"<div class='tile'><b>{n}</b><span>cards</span></div>" for n in range(4))
    page = show(f"<div class='tiles' style='width:350px;--cell-min:6.5rem'>{cells}</div>")
    tops = page.eval_on_selector_all(".tile", "es => es.map(e => Math.round(e.getBoundingClientRect().top))")
    assert sorted(tops.count(t) for t in set(tops)) == [2, 2], tops


def test_a_heading_whose_word_is_within_a_pixel_of_the_room_is_fitted_with_a_pixel_to_spare(
    show: Any,
) -> None:
    head = (
        "<div style='width:{}'><h1 id='h' style='display:block;padding:0'><span id='w'>{}</span></h1></div>"
    )
    word = "Counterspellbinding"
    wide = show(head.format("900px", word))
    room = wide.evaluate("() => Math.ceil(document.getElementById('w').getBoundingClientRect().width)")
    page = show(head.format(f"{room}px", word))
    got = page.evaluate(
        "() => { const h = document.getElementById('h');"
        " return [h.parentElement.clientWidth, document.getElementById('w').getBoundingClientRect().width]; }"
    )
    assert got[0] == room
    assert got[1] <= room - 0.95, got


def test_a_menu_button_placed_in_its_row_moves_with_the_row(show: Any) -> None:
    page = show(
        "<div id='above' style='height:40px'></div>"
        "<div id='row' style='width:300px;height:80px'><button id='k'>x</button></div>"
    )
    gaps = page.evaluate(
        """() => {
          const k = document.getElementById('k'), row = document.getElementById('row');
          k.className = 'ww-trail';
          k.style.setProperty('--ww-t', '10px');
          const gap = () => k.getBoundingClientRect().top - row.getBoundingClientRect().top;
          const first = gap();
          document.getElementById('above').style.height = '200px';
          return [first, gap()];
        }"""
    )
    assert gaps == pytest.approx([10, 10], abs=1)


def test_a_text_boxs_sides_give_way_on_a_very_narrow_screen_only(show: Any) -> None:
    sides = {}
    for width in (320, 1000):
        page = show("<input type='text' id='i' value='Fliers'>", width=width)
        page.evaluate(
            sized("() => document.documentElement.style.setProperty('font-size', '28px', 'important')")
        )
        drawn(page)
        sides[width] = page.evaluate(
            "() => parseFloat(getComputedStyle(document.getElementById('i')).paddingLeft)"
        )
    assert sides[1000] == pytest.approx(28, abs=1)
    assert sides[320] <= 14, sides


def test_a_long_page_address_on_the_speed_card_wraps_inside_its_row(show: Any) -> None:
    page = show(
        f"<style>{admin.ADMIN_CSS}</style><div class='ao'><section id='speed' style='width:180px'>"
        "<div class='ui-row'><p class='lab' id='lab'>/history/reports/{rid}/head-to-head/history</p></div>"
        "</section></div>"
    )
    assert past_the_edge(page, "#speed") <= 1


def test_the_compare_field_keeps_its_room_and_sends_the_button_under_it_at_large_text(show: Any) -> None:
    page = show(
        f"<style>{deckpage.COMPARE_CSS}</style><form class='cmp-form' style='width:300px'><div class='row'>"
        "<div class='field fld'><label for='w'>Other deck</label><input id='w' type='text'></div>"
        "<button id='go' type='button'>Compare</button></div></form>"
    )
    page.evaluate(sized("() => document.documentElement.style.setProperty('font-size', '28px', 'important')"))
    drawn(page)
    field, button = page.locator("#w").bounding_box(), page.locator("#go").bounding_box()
    assert field["width"] >= 290, field
    assert button["y"] >= field["y"] + field["height"], (field, button)


DOT_STARTS = """e => {
  const w = document.createTreeWalker(e, NodeFilter.SHOW_TEXT), r = document.createRange();
  let before = null, hit = null;
  for (let t = w.nextNode(); t; t = w.nextNode()) for (let i = 0; i < t.length; i++) {
    if (!t.data[i].trim()) continue;
    r.setStart(t, i); r.setEnd(t, i + 1);
    const top = r.getBoundingClientRect().top;
    if (t.data[i] === '·') hit = top > before + 5;
    before = top;
  }
  return hit;
}"""


def test_a_dot_after_a_shorter_word_that_breaks_never_starts_a_line_either(show: Any) -> None:
    page = show(
        "<p id='p' style='width:50px;overflow-wrap:anywhere;font:14px/20px monospace'>Abcdefghij · Jan 1</p>"
    )
    starts = page.locator("#p").evaluate(DOT_STARTS)
    assert starts is False


def test_a_dot_after_a_name_that_just_fits_its_line_takes_the_names_last_part_along(show: Any) -> None:
    page = show(
        "<p id='p' style='width:122px;overflow-wrap:break-word;font:14px/20px monospace'>"
        "by Abcdef_Ghi_Klm · Jan 1</p>"
    )
    starts = page.locator("#p").evaluate(DOT_STARTS)
    assert starts is False
    lines = page.locator("#p").evaluate(
        """e => { const r = document.createRange(); r.selectNodeContents(e.querySelector('.glue'));
          return [e.querySelector('.glue').textContent, r.getClientRects().length]; }"""
    )
    assert lines == ["Klm ·", 1]


@pytest.mark.parametrize("before", [60, 200])
def test_a_dot_keeps_its_place_when_the_line_becomes_wider_or_narrower(show: Any, before: int) -> None:
    page = show(
        f"<p id='p' style='width:{before}px;overflow-wrap:break-word;font:14px/20px monospace'>"
        "by Abcdef_Ghi_Klm · Jan 1</p>"
    )
    page.evaluate("() => { document.querySelector('#p').style.width = '122px'; }")
    settled(page)
    redrawn(page)
    assert page.locator("#p").evaluate(DOT_STARTS) is False
    assert page.locator("#p .glue").all_text_contents() == ["Klm ·"]
    assert page.locator("#p").inner_text().split() == "by Abcdef_Ghi_Klm · Jan 1".split()
