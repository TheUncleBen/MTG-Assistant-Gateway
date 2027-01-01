from __future__ import annotations

import mimetypes
from collections.abc import Callable, Iterator
from typing import Any
from urllib.parse import urlsplit

import pytest

from mtg_gateway import deckpage, searchpanel, theme

from .test_cardsearch_browser import _chromium
from .test_text_zoom_browser import ROOT_200
from .waits import frame, open_page, settled

pytest.importorskip("playwright")

BASE = "http://app.test"
PHONE = {"viewport": {"width": 390, "height": 800}, "has_touch": True, "is_mobile": True}
SMALL = {"viewport": {"width": 320, "height": 700}, "has_touch": True, "is_mobile": True}
DESK = {"viewport": {"width": 1280, "height": 900}}

BOX = """e => { const r = e.getBoundingClientRect();
  return {x: r.x, y: r.y, width: r.width, height: r.height, right: r.right, bottom: r.bottom}; }"""
STYLE = "([e, p, pseudo]) => getComputedStyle(e, pseudo).getPropertyValue(p)"
WORD_LINES = """([e, word]) => { const walk = document.createTreeWalker(e, NodeFilter.SHOW_TEXT);
  for (let t = walk.nextNode(); t; t = walk.nextNode()) {
    const at = t.nodeValue.indexOf(word);
    if (at < 0) continue;
    const r = document.createRange(); r.setStart(t, at); r.setEnd(t, at + word.length);
    return new Set([...r.getClientRects()].filter(q => q.width).map(q => Math.round(q.top))).size;
  }
  return 0; }"""
ON_TOP = """e => { const r = e.getBoundingClientRect();
  return e.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)); }"""


def box(page: Any, selector: str) -> dict[str, float]:
    return page.eval_on_selector(selector, BOX)


def style(page: Any, selector: str, prop: str, pseudo: str | None = None) -> str:
    return page.evaluate(STYLE, [page.query_selector(selector), prop, pseudo])


def sideways(page: Any) -> int:
    return page.evaluate("document.documentElement.scrollWidth") - page.viewport_size["width"]


def lines(page: Any, selector: str, word: str) -> int:
    return page.evaluate(WORD_LINES, [page.query_selector(selector), word])


def big_text(page: Any) -> None:
    page.evaluate(ROOT_200)
    frame(page)
    settled(page)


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
        signed_in: bool = True,
        deck: bool = False,
        scripts: tuple[str, ...] = (),
        csp: bool = False,
        font: str = "",
        agent: str = "",
        script_files: bool = True,
        current: str = "/decks",
    ) -> Any:
        monkeypatch.setattr(theme, "in_app", lambda: bool(agent))
        head = theme.stylesheet_link("deck.css") if deck else ""
        head += "".join(f"<script src='/static/{s}' defer></script>" for s in scripts)
        if font:
            head += f"<style>body,input,button{{font-family:'{font}' !important}}</style>"
        doc = theme.render(
            "Page",
            body,
            site="Gateway",
            signed_in=signed_in,
            csrf="ab12",
            admin=True,
            head_extra=head,
            current=current,
        )
        html = bytes(doc.body).decode()
        ctx = browser.new_context(**how, **({"user_agent": agent} if agent else {}))
        contexts.append(ctx)

        def serve(route: Any) -> None:
            path = urlsplit(route.request.url).path
            if path == "/p":
                headers = {"content-security-policy": theme.DEFAULT_CSP} if csp else {}
                route.fulfill(content_type="text/html; charset=utf-8", body=html, headers=headers)
                return
            name = path.removeprefix("/static/")
            file = theme.STATIC_DIR / name
            if name in theme.STYLESHEETS:
                route.fulfill(content_type="text/css", body=theme.STYLESHEETS[name]())
            elif path.startswith("/static/") and file.is_file() and (script_files or file.suffix != ".js"):
                kind = mimetypes.guess_type(name)[0] or "application/octet-stream"
                route.fulfill(content_type=kind, body=file.read_bytes())
            else:
                route.fulfill(status=404, content_type="application/json", body="{}")

        ctx.route(f"{BASE}/**", serve)
        page = ctx.new_page()
        if csp:
            page.add_init_script(
                "window.blocked = [];"
                "document.addEventListener('securitypolicyviolation', e => blocked.push(e.blockedURI));"
            )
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


def test_a_forms_save_inside_a_drop_down_keeps_its_orange_over_the_menu_item_rule(show: Any) -> None:
    page = show(
        "<details class='dd' open><summary class='btn'>Details</summary><div class='menu'>"
        "<form><div class='actions'><button type='button' class='primary'>Save</button></div></form>"
        "<a href='#x'>Open</a></div></details><button type='button' class='primary' id='ref'>Save</button>",
        how=DESK,
    )
    for prop in ("background-color", "border-top-color", "border-top-left-radius"):
        assert style(page, ".menu button.primary", prop) == style(page, "#ref", prop), prop
    assert style(page, ".menu a", "background-color") != style(page, "#ref", "background-color")


def test_a_list_opened_from_the_filters_sheet_is_above_it_and_its_dim_covers_the_sheet(show: Any) -> None:
    sheet = searchpanel.filters_sheet(
        "<label for='r'>Rarity</label><select id='r' name='r'><option>Common</option>"
        "<option>Rare</option></select>",
        show_html="<button type='button' class='sp-show'>Show</button>",
        clear_html="",
        size=False,
    )
    page = show(
        "<form class='spanel'><button type='button' class='btn fbtn sp-open'>Filters "
        f"<span class='n'></span></button>{sheet}</form>",
        scripts=("select.js", "searchpanel.js"),
    )
    page.tap(".sp-open")
    page.tap("#sp-filters .msel-btn")
    page.wait_for_selector(".msel-list [role=option]")
    settled(page)
    assert page.eval_on_selector(".msel-list [role=option]", ON_TOP)
    covered = page.eval_on_selector(
        "#sp-filters .sp-sheet-head",
        "e => { const r = e.getBoundingClientRect();"
        " return document.elementFromPoint(r.x + 5, r.y + 5).className; }",
    )
    assert covered == "msel-scrim"


def test_the_ticks_check_picture_loads_under_the_pages_image_policy(show: Any) -> None:
    page = show("<label><input type='checkbox' checked> Mine</label>", csp=True)
    picture = style(page, "input[type=checkbox]", "background-image")
    assert picture.startswith('url("')
    page.evaluate(
        "u => new Promise(done => { const i = new Image(); i.onload = i.onerror = done; i.src = u; })",
        picture[5:-2],
    )
    assert page.evaluate("blocked") == []


FOLDS = (
    "<details><summary class='fold-btn' id='fold'>Show the cards</summary></details>"
    "<details><summary><span class='disc' id='count'>Show the cards</span></summary></details>"
    "<button type='button' class='disc pre-all' aria-expanded='false'>Show all</button>"
)
TURN = """e => { const m = new DOMMatrix(getComputedStyle(e, '::after').transform);
  return Math.round(Math.atan2(m.b, m.a) * 180 / Math.PI); }"""


@pytest.mark.parametrize("capsule", ["#fold", "#count"], ids=["a-folds-summary", "beside-a-count"])
def test_a_capsule_looks_36px_tall_inside_a_44px_tap_area(show: Any, capsule: str) -> None:
    page = show(FOLDS)
    assert box(page, capsule)["height"] == 44
    edge = sum(float(style(page, capsule, f"border-{s}-width")[:-2]) for s in ("top", "bottom"))
    assert 44 - edge == 36
    assert style(page, capsule, "border-top-color") == "rgba(0, 0, 0, 0)"
    assert style(page, capsule, "background-clip") == "padding-box"


def test_a_capsules_chevron_grows_with_the_words_beside_it(show: Any) -> None:
    page = show(FOLDS)
    sizes = []
    for big in (False, True):
        if big:
            big_text(page)
        chevron = float(style(page, "#fold", "width", "::after")[:-2])
        sizes.append((chevron, float(style(page, "#fold", "font-size")[:-2])))
    assert sizes[0][0] == 6
    assert sizes[1][0] / sizes[1][1] >= 0.3


def test_a_capsule_beside_a_count_has_the_shape_of_a_folds_own(show: Any) -> None:
    page = show(FOLDS)
    shapes = [
        [style(page, capsule, side) for side in ("padding-left", "padding-right", "column-gap")]
        for capsule in ("#count", "#fold")
    ]
    assert shapes[0] == shapes[1], shapes


def test_a_show_all_capsules_chevron_turns_over_once_the_list_is_open(show: Any) -> None:
    page = show(FOLDS)
    button = page.query_selector("button.disc")
    shut = button.evaluate(TURN)
    button.evaluate("e => e.setAttribute('aria-expanded', 'true')")
    settled(page)
    assert (button.evaluate(TURN) - shut) % 360 == 180


def test_at_large_text_a_capsule_keeps_its_sides_and_its_long_word_whole(show: Any) -> None:
    words = "Importing the CSV on archidekt.com: column types"
    page = show(
        f"<details class='csvhelp'><summary class='fold-btn'><span class='t'>{words}</span></summary>"
        "</details>",
        how=SMALL,
    )
    assert style(page, "summary.fold-btn", "padding-left") == "12.04px"
    big_text(page)
    assert lines(page, "summary.fold-btn", "archidekt.com:") == 1
    assert style(page, "summary.fold-btn", "padding-left") == "24.08px"


def test_the_switchs_track_and_thumb_grow_with_the_text(show: Any) -> None:
    page = show("<label class='switch'><input type='checkbox'><span class='track'></span> Quiet</label>")
    small = box(page, ".switch .track")
    thumb = float(style(page, ".switch .track", "width", "::after")[:-2])
    assert (small["width"], small["height"]) == (40, 20)
    big_text(page)
    big = box(page, ".switch .track")
    assert big["width"] >= 70 and big["height"] >= 35
    assert float(style(page, ".switch .track", "width", "::after")[:-2]) >= thumb * 1.7


def test_filtering_dims_the_list_at_once_and_never_hides_it(show: Any) -> None:
    page = show("<section class='pre-grp'><p>Precons</p></section>")
    assert style(page, ".pre-grp", "opacity") == "1"
    page.eval_on_selector("main", "e => e.setAttribute('aria-busy', 'true')")
    settled(page)
    assert 0.4 <= float(style(page, ".pre-grp", "opacity")) < 1


def test_the_spinner_is_drawn_only_while_a_button_is_busy(show: Any) -> None:
    page = show(
        "<button type='button' id='idle'>Save</button>"
        "<button type='button' id='done' aria-busy='false'>Save</button>"
        "<button type='button' id='busy' aria-busy='true'>Save</button>",
        how=DESK,
    )
    assert style(page, "#busy", "content", "::after") != "none"
    assert style(page, "#idle", "content", "::after") == "none"
    assert style(page, "#done", "content", "::after") == "none"


def test_under_reduced_motion_the_spinner_still_pulses_while_other_motion_stops(show: Any) -> None:
    page = show(
        "<span class='ui-spin'></span><button type='button' aria-busy='true'>Save</button>",
        how={**PHONE, "reduced_motion": "reduce"},
    )
    assert style(page, ".ui-spin", "animation-name") == "ui-spin-pulse"
    assert style(page, "button[aria-busy]", "animation-name", "::after") == "ui-spin-pulse"


LONG_PATH = "/decks/every_printing_of_every_card_in_it_with_its_price_and_its_color_tags"


def test_a_long_path_in_a_disclosure_breaks_rather_than_widen_the_page(show: Any) -> None:
    page = show(
        f"<details class='disclosure' open><summary class='fold-btn'>Pages</summary><ul><li>{LONG_PATH}"
        "</li></ul></details>",
        how=SMALL,
        script_files=False,
    )
    page.evaluate(ROOT_200)
    assert sideways(page) <= 0
    assert box(page, ".disclosure li")["right"] <= 320


def test_a_control_with_a_members_long_name_shrinks_inside_its_row(show: Any) -> None:
    name = "Quillonmarrowfennickadderbyoakenshieldtt"
    page = show(
        f"<div class='social'><button type='button' class='soc'><span>Follow {name}</span></button></div>"
        f"<div class='chips'><button type='button'>{name}</button></div>",
        how=SMALL,
        deck=True,
    )
    for control in ("button.soc", ".chips button"):
        assert box(page, control)["right"] <= 320, control
    assert sideways(page) <= 0


def test_a_deck_tiles_tag_wraps_at_its_spaces_with_the_deck_pages_own_sheet(show: Any) -> None:
    words = ["green", "stompy", "mana", "ramp", "with", "many", "large", "forest", "beasts"]
    decks = [{"id": 7, "name": "Grove", "tags": [" ".join(words)]}]
    page = show(deckpage.deck_list_html(decks), how=SMALL, deck=True)
    big_text(page)
    assert box(page, ".tags .pill")["height"] > 2 * float(style(page, ".tags .pill", "font-size")[:-2])
    assert [w for w in words if lines(page, ".tags .pill", w) != 1] == []


def test_the_line_a_tiles_menu_button_moves_to_keeps_room_so_no_word_is_under_it(show: Any) -> None:
    decks = [{"id": 7, "name": "Brineswallowtid", "format_name": "standard brawl with rivals"}]
    page = show(deckpage.deck_list_html(decks), how=SMALL, deck=True)
    big_text(page)
    page.wait_for_selector(".ww-trail")
    settled(page)
    under = page.evaluate(
        """() => { const k = document.querySelector('.ww-trail').getBoundingClientRect();
          const line = document.querySelector('.ww-room, .ww-below');
          const walk = document.createTreeWalker(line, NodeFilter.SHOW_TEXT), hits = [];
          for (let t = walk.nextNode(); t; t = walk.nextNode()) {
            const r = document.createRange(); r.selectNodeContents(t);
            for (const q of r.getClientRects())
              if (q.right > k.left + 1 && q.left < k.right - 1 && q.bottom > k.top && q.top < k.bottom)
                hits.push(t.nodeValue);
          }
          return hits; }"""
    )
    assert under == []
    dots = box(page, ".ww-trail")
    if page.locator(".ww-below").count():
        assert float(style(page, ".ww-below", "padding-bottom")[:-2]) >= dots["height"]
    else:
        assert float(style(page, ".ww-room", "padding-right")[:-2]) >= dots["width"]


def test_a_row_of_cards_stays_44px_over_the_deck_pages_own_30px_rows(show: Any) -> None:
    page = show(
        "<ul class='rows'><li class='row'><span class='q'>1</span><span class='n'>"
        "<span class='name'>Forest</span></span></li></ul>",
        how=DESK,
        deck=True,
    )
    assert box(page, "ul.rows .row")["height"] >= 44


def test_every_control_is_44px_with_a_mouse_too(show: Any) -> None:
    page = show(
        "<label class='switch'><input type='checkbox' aria-label='Quiet'><span class='track'></span></label>",
        how=DESK,
    )
    assert page.evaluate("() => matchMedia('(pointer: fine)').matches")
    switch = box(page, ".switch")
    assert switch["height"] >= 44 and switch["width"] >= 44


def test_a_plain_fold_stays_a_list_item_so_it_keeps_its_marker(show: Any) -> None:
    page = show("<details><summary id='plain'>Why</summary><p>Because.</p></details>", how=DESK)
    assert style(page, "#plain", "display") == "list-item"
    assert box(page, "#plain")["height"] >= 44


def test_the_more_tab_takes_no_summary_padding_that_would_grow_the_bar(show: Any) -> None:
    page = show("<p>Decks</p>")
    more, place = (style(page, q, "padding-top") for q in (".tabbar details.more > summary", ".tabbar > a"))
    assert more == place
    assert box(page, ".tabbar details.more > summary")["height"] == box(page, ".tabbar > a")["height"]
