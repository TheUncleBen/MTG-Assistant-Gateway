from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from mtg_gateway import collection, lists_page, watchlist_page

from . import test_kept_binder_hub_browser as hub
from .test_binder_release3 import _tags
from .test_collection_page_browser import _seed as seed_binder
from .test_kept_binder_hub_browser import chromium  # noqa: F401
from .test_round8_g5_browser import _custom
from .test_round8_g5_looks import LONG, _one, _opener, _rects, _watch
from .test_round8_g5_looks import site as full  # noqa: F401
from .waits import frame, settled


@pytest.fixture(scope="module")
def lists(chromium: Any, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Callable[..., Any]]:  # noqa: F811
    tmp: Path = tmp_path_factory.mktemp("small")
    s = hub.build(tmp)
    _tags(SimpleNamespace(ark=s.ark), "Trade binder", "Keep")
    seed_binder(s, 3)
    s.app.state.gateway.decks.archidekt_budget.per_window = 100_000
    s.ark.account.customs["alice"] = [_custom(1, "Aaa Card")]
    s.ark.account.templates["alice"] = [
        {"id": 1, "name": "Ramp", "includedInDeck": True, "includedInPrice": True, "isPremier": False}
    ]
    with hub.serving(s):
        sid = hub.sign_in(s)
        s.app.state.gateway.prices.create_list("user-1", "My wants")
        _watch(s, [f"{LONG}issimusandmore", "Opt"])
        with s.db.tx() as c:
            c.execute("UPDATE watch_cards SET scryfall_id = ''")
        yield _opener(chromium, s, sid)


def _pin(name: str) -> dict[str, Any]:
    return {"id": "7", "name": name, "uid": "", "quantity": 1, "notes": ""}


def test_n53_the_hint_to_pin_stands_once_on_an_empty_page() -> None:
    empty = lists_page.pins_tab({"items": []}, "c", {})
    assert empty.count("card's menu") + empty.count("card&#x27;s menu") == 1, empty
    filled = lists_page.pins_tab({"items": [_pin("Sol Ring")]}, "c", {})
    assert "Pin from a card" in filled


def test_n198_the_only_pin_is_named_when_it_goes() -> None:
    page = lists_page.pins_tab({"items": [_pin("Sol Ring")]}, "c", {"box": "pin-all"})
    assert "Remove your pinned card?" not in page and page.count("Remove the pin on “Sol Ring”?") >= 1


def test_n64_n189_n210_n216_the_words() -> None:
    words = [label for _key, _name, label, _unit in watchlist_page.DEFAULT_FIELDS]
    assert words[:3] == [
        "Below the price when added",
        "Above the price when added",
        "A move in one day of more than",
    ]
    assert "With the deck's default, Archidekt chooses the category." in lists_page.ADD_CUSTOM_NOTE
    source = Path(collection.__file__).read_text()
    joined = re.sub(r'"\s*"', "", source)
    assert "A card that doesn't come in this finish stays as it is, and you are told." in joined
    assert "A printing with no such finish" not in joined


def test_n210_n219_the_boxes_of_the_watchlist(full: Any) -> None:  # noqa: F811
    with full("/watchlist?box=deck", 834) as page:
        assert page.locator("label[for=w-deckref]").inner_text() == "Archidekt link or deck ID"
    with full("/watchlist?box=defaults", 834) as page:
        assert page.get_by_label("Ignore moves smaller than").is_visible()


def test_n63_the_dollar_stands_before_the_number(full: Any) -> None:  # noqa: F811
    with full("/binder/settings", 412) as page:
        field = page.locator(".bn-num", has_text="Ignore moves smaller than")
        unit, box = field.locator(".unit").bounding_box(), field.locator("input").bounding_box()
        assert unit["x"] - box["x"] < 20
        assert field.locator("input").evaluate("e => getComputedStyle(e).textAlign") == "right"


@pytest.mark.parametrize("width", [360, 412, 600, 834, 984, 1280, 1920])
def test_n65_the_rows_of_the_binder_have_one_height(lists: Any, width: int) -> None:
    with lists("/binder", width) as page:
        assert page.locator(".bn-lib .yrow.wlrow").count()
        assert {round(r["height"]) for r in _rects(page, ".bn-lib .yrow")} == {51}


ROWS = """() => [...document.querySelectorAll('.bn-row')].filter(r => r.offsetHeight).map(r => {
  const box = s => { const e = r.querySelector(s); return e ? e.getBoundingClientRect().toJSON() : null; };
  return {nm: box('.nm'), pt: box('.pt'), pr: box('.pr'), pic: box('.pic'), all: box('.bn-open'),
    chip: box('.meta > *'), row: r.getBoundingClientRect().toJSON()}; })"""


@pytest.mark.parametrize(("width", "zoom"), [(360, 100), (412, 100), (600, 100), (834, 100), (834, 200)])
def test_n66_the_label_stands_equally_close_under_a_short_and_a_long_name(
    full: Any,  # noqa: F811
    width: int,
    zoom: int,
) -> None:
    with full("/binder?show=all", width, zoom=zoom) as page:
        rows = [r for r in page.evaluate(ROWS) if r["chip"] and r["chip"]["top"] > r["pt"]["bottom"]]
        gaps = [r["chip"]["top"] - max(r["pt"]["bottom"], r["pr"]["bottom"]) for r in rows]
        assert len(gaps) >= 5 and max(gaps) - min(gaps) <= 6 and max(gaps) <= 12 * zoom / 100, gaps
        assert all(
            r["pic"]["bottom"] <= r["row"]["bottom"] and r["nm"]["left"] >= r["pic"]["right"] for r in rows
        )


@pytest.mark.parametrize("width", [673, 720, 800])
def test_n70_the_price_stands_at_the_right_of_the_printing(full: Any, width: int) -> None:  # noqa: F811
    with full("/binder?show=all", width, zoom=200) as page:
        rows = page.evaluate(ROWS)
        assert len(rows) >= 5
        for r in rows:
            assert r["pr"]["top"] < r["pt"]["bottom"] and r["pr"]["left"] >= r["pt"]["right"] - 1, r
            assert abs(r["pr"]["right"] - r["all"]["right"]) <= 2, r


@pytest.mark.parametrize(("width", "zoom"), [(884, 200), (1280, 200), (1920, 200)])
def test_n69_a_list_above_the_search_shows_the_way_back(full: Any, width: int, zoom: int) -> None:  # noqa: F811
    with full("/binder?show=all", width, zoom=zoom) as page:
        assert _one(page, ".bn-main")["top"] < _one(page, ".bn-lib")["top"]
        back = _one(page, ".bn-one .ui-back-line")
        assert back["bottom"] <= _one(page, ".bn-main")["top"]


@pytest.mark.parametrize("width", [360, 1280])
def test_n68_a_name_too_small_to_read_leaves_its_picture_place_empty(lists: Any, width: int) -> None:
    with lists("/watchlist", width) as page:
        settled(page)
        frame(page)
        shown = page.evaluate(
            "() => Object.fromEntries([...document.querySelectorAll('.w-t .thumb > .ph')].map(e => "
            "[e.textContent.slice(0, 3), getComputedStyle(e).visibility]))"
        )
        assert shown == {"Asm": "hidden", "Opt": "visible"}


@pytest.mark.parametrize(("width", "zoom"), [(360, 200), (412, 200), (412, 100)])
def test_n71_the_dots_of_every_binder_tag_stand_at_its_color(lists: Any, width: int, zoom: int) -> None:
    with lists("/lists/btags", width, zoom=zoom) as page:
        page.evaluate(
            "([name]) => { const r = document.querySelector('.lp-tag > .tr:not(.th)');"
            "r.querySelector('.t').textContent = name; }",
            ["landfallandrampsynergieswithanextralongname"],
        )
        settled(page)
        frame(page)
        rows = page.evaluate(
            """() => [...document.querySelectorAll('.lp-tag > .tr:not(.th)')].map(r => {
              const mid = q => (q.top + q.bottom) / 2, one = s => r.querySelector(s).getBoundingClientRect();
              return [r.classList.contains('wide-word'), mid(one('.kebab')) - mid(one('.sm-only'))]; })"""
        )
        assert len(rows) >= 2
        if any(wide for wide, _off in rows):
            assert all(abs(off) <= 3 for _wide, off in rows), rows
        else:
            assert zoom == 100, rows


@pytest.mark.parametrize("width", [360, 834])
def test_n215_the_first_switch_of_a_custom_card_stands_close_under_the_faces(lists: Any, width: int) -> None:
    with lists("/lists/custom?new=1", width) as page:
        faces, switch = _one(page, "#cc-box .lp-faces"), _one(page, "#cc-box .lp-switch")
        assert switch["top"] - faces["bottom"] <= 12


FIRST = """() => {
  const box = [...document.querySelectorAll('.mtgbox')].find(b => b.offsetHeight);
  const body = box.querySelector('.body');
  const first = [...body.querySelectorAll('*')].find(e => e.offsetHeight > 2
    && !e.matches('form, .sr-only, script'));
  return first.getBoundingClientRect().top - body.getBoundingClientRect().top
    - parseFloat(getComputedStyle(body).paddingTop); }"""


@pytest.mark.parametrize(
    "path", ["/lists/custom?delete=1", "/lists/templates?delete=1", "/lists/templates?add=1"]
)
@pytest.mark.parametrize("width", [360, 834])
def test_n217_a_box_starts_right_under_its_title(lists: Any, path: str, width: int) -> None:
    with lists(path, width) as page:
        assert page.evaluate(FIRST) <= 1


@pytest.mark.parametrize("zoom", [100, 200])
def test_n245_n246_the_choices_of_the_price_alerts_stand_close(full: Any, zoom: int) -> None:  # noqa: F811
    with full("/binder?show=all", 834, zoom=zoom) as page:
        page.locator(".bn-select").click()
        page.locator(".bn-tick").first.check()
        page.locator("[data-bulk=alerts]").click()
        page.locator("#bn-alerts").wait_for()
        page.locator("#bn-alerts [value=defaults]").check()
        frame(page)
        small, own = (
            _one(page, "#bn-alerts .bn-choice small"),
            _rects(page, "#bn-alerts .bn-choice label > span")[1],
        )
        labels, acts = _rects(page, "#bn-alerts .bn-choice label"), _one(page, "#bn-alerts .acts")
        assert own["top"] - small["bottom"] <= 20 * zoom / 100
        assert acts["top"] - labels[1]["bottom"] <= 16 * zoom / 100
        assert min(r["height"] for r in labels) >= 44


@pytest.mark.parametrize(("width", "zoom"), [(600, 100), (884, 200), (984, 200), (884, 100), (1280, 200)])
def test_the_card_size_of_the_watchlist_never_leaves_most_of_its_line_empty(
    full: Any,  # noqa: F811
    width: int,
    zoom: int,
) -> None:
    with full("/watchlist", width, zoom=zoom) as page:
        line, label, switch, button = (
            page.locator(f"#w-cards {q}").first.bounding_box()
            for q in (".w-secacts", ".w-size .lbl", ".sizeseg", ".w-secacts > .btn")
        )
        assert abs(switch["x"] + switch["width"] - line["x"] - line["width"]) <= 1
        if switch["y"] >= button["y"] + button["height"]:
            assert abs(label["x"] - line["x"]) <= 1, (label, line)
            assert switch["x"] - label["x"] - label["width"] <= 16, (label, switch)


BESIDE = """() => [...document.querySelectorAll('ul.collgrid > li.cc')].map(t => {
  const at = q => t.querySelector(q).getBoundingClientRect().toJSON(), name = t.querySelector('.name');
  const g = document.createRange(), text = name.firstChild;
  const torn = [...text.data.matchAll(/\\S+/g)].filter(m => { g.setStart(text, m.index);
    g.setEnd(text, m.index + m[0].length);
    return new Set([...g.getClientRects()].map(q => Math.round(q.top))).size > 1; }).length;
  return {name: text.data, torn, pic: at('.pic'), nm: at('.name'), act: at('.ui-step'), dots: at('.kebab'),
    facts: [...t.querySelector('.ty').childNodes].map(n => { g.selectNodeContents(n);
      return [...g.getClientRects()].map(q => q.toJSON()); }).flat()}; })"""


@pytest.mark.parametrize("select", [False, True])
@pytest.mark.parametrize("width", [360, 412])
def test_n59_a_binder_card_in_one_column_has_its_words_beside_the_picture(
    full: Any,  # noqa: F811
    width: int,
    select: bool,
) -> None:
    with full("/collection?view=grid", width, zoom=200) as page:
        page.evaluate(
            "() => { document.querySelectorAll('ul.collgrid .name')[1].textContent ="
            " 'Transcendentalism Keeper'; }"
        )
        if select:
            page.locator("button", has_text="Select").first.click()
        frame(page)
        tiles = page.evaluate(BESIDE)
        assert page.evaluate("() => document.documentElement.scrollWidth <= innerWidth")
        [long] = [t for t in tiles if t["name"].startswith("Transcend")]
        assert not long["torn"] and long["nm"]["top"] >= long["pic"]["bottom"]
        rest = [t for t in tiles if len(max(t["name"].split(), key=len)) < 12]
        assert len(rest) >= 4
        for t in rest:
            assert not t["torn"] and min(t["nm"]["left"], t["act"]["left"]) >= t["pic"]["right"], t
            assert t["nm"]["top"] - t["pic"]["top"] <= 24 and t["act"]["right"] <= width - 14 + 1, t
            dots = t["dots"]
            assert not [
                q
                for q in t["facts"]
                if q["right"] > dots["left"] + 1
                and q["left"] < dots["right"] - 1
                and q["bottom"] > dots["top"] + 1
                and q["top"] < dots["bottom"] - 1
            ], t


def test_n59_a_large_card_and_a_wide_page_keep_the_words_below(full: Any) -> None:  # noqa: F811
    for width, zoom, size in ((412, 200, "l"), (412, 100, "m"), (834, 200, "m")):
        with full("/collection?view=grid", width, zoom=zoom) as page:
            page.evaluate("s => { document.documentElement.dataset.cardSize = s; }", size)
            frame(page)
            assert all(t["nm"]["top"] >= t["pic"]["bottom"] - 1 for t in page.evaluate(BESIDE)), (width, size)


@pytest.mark.parametrize("width", [320, 360, 412])
def test_n59_two_cards_side_by_side_keep_their_whole_width(full: Any, width: int) -> None:  # noqa: F811
    with full("/collection?view=grid", 360 if width == 320 else width) as page:
        page.set_viewport_size({"width": width, "height": 800})
        frame(page)
        ends = page.evaluate(
            "() => [...document.querySelectorAll('ul.collgrid > li.cc')].map(t => "
            "t.getBoundingClientRect().right - t.querySelector('.kebab').getBoundingClientRect().right)"
        )
        assert ends and max(ends) <= 1, ends


@pytest.mark.parametrize(("width", "zoom"), [(360, 100), (360, 200), (412, 250)])
def test_n59_a_long_tag_breaks_inside_its_card(full: Any, width: int, zoom: int) -> None:  # noqa: F811
    with full("/collection?view=grid", width, zoom=zoom) as page:
        page.evaluate(
            "() => document.querySelectorAll('ul.collgrid .tagrow .tag').forEach(t => "
            "{ t.lastChild.textContent = 'Commanderstaplesforeveryone'; })"
        )
        frame(page)
        assert page.evaluate("() => document.documentElement.scrollWidth <= innerWidth")
        page.locator("button", has_text="Select").first.click()
        frame(page)
        for t in page.evaluate(BESIDE):
            tick = (
                page.locator("ul.collgrid > li.cc", has_text=t["name"]).first.locator(".chk").bounding_box()
            )
            beside = t["nm"]["top"] < t["pic"]["bottom"]
            assert not beside or zoom == 100 or tick["x"] >= t["pic"]["right"] - 1, t


@pytest.mark.parametrize("width", [360, 834, 984, 1280])
def test_n65_an_own_list_keeps_air_and_its_own_press_area_at_large_text(lists: Any, width: int) -> None:
    with lists("/binder", width, zoom=200) as page:
        row = page.locator(".bn-lib .yrow.wlrow").first
        box, link = row.bounding_box(), row.locator("a.lbl").bounding_box()
        assert link["y"] >= box["y"] - 1
        assert link["y"] + link["height"] <= box["y"] + box["height"] + 1, (link, box)
        air = row.evaluate(
            "e => { const g = document.createRange(); g.selectNodeContents(e.querySelector('a.lbl > span'));"
            " const w = g.getBoundingClientRect(), r = e.getBoundingClientRect();"
            " return Math.min(w.top - r.top, r.bottom - w.bottom); }"
        )
        assert air >= 8, air


def test_n59_no_fact_breaks_inside_a_word_at_the_largest_text(full: Any) -> None:  # noqa: F811
    with full("/collection?view=grid", 360, zoom=250) as page:
        page.set_viewport_size({"width": 320, "height": 800})
        frame(page)
        torn = page.evaluate(
            """() => [...document.querySelectorAll('ul.collgrid .ty')].flatMap(t => {
              const w = document.createTreeWalker(t, NodeFilter.SHOW_TEXT);
              const out = [], g = document.createRange();
              while (w.nextNode()) for (const m of w.currentNode.data.matchAll(/[^\\s\u00a0]+/g)) {
                g.setStart(w.currentNode, m.index); g.setEnd(w.currentNode, m.index + m[0].length);
                if (new Set([...g.getClientRects()].map(q => Math.round(q.top))).size > 1) out.push(m[0]); }
              return out; })"""
        )
        assert torn == [], torn
