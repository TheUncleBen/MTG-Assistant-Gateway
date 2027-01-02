from __future__ import annotations

import re
from typing import Any

import pytest

from mtg_gateway import browse, watchlist_page

from .test_binder_lists_search_browser import listed
from .test_look_points_browser import site, visit
from .waits import expect, open_page, redrawn, settled

pytest.importorskip("playwright")

__all__ = ["listed", "site", "visit"]

LOOKS = """(sel) => [...document.querySelectorAll(sel)].filter((e) => e.checkVisibility()).map((e) => {
  const s = getComputedStyle(e); return [s.fontWeight, s.fontSize, s.paddingLeft].join(' '); })"""
BOX = """(e) => { const r = e.getBoundingClientRect();
  return {x: r.left, y: r.top, w: r.width, h: r.height, mid: r.top + r.height / 2}; }"""
LINE = """(e) => { const g = document.createRange(); g.selectNodeContents(e);
  const r = [...g.getClientRects()].find((x) => x.width > 1); return r ? r.top + r.height / 2 : -999; }"""


def _box(found: Any) -> dict[str, float]:
    return found.evaluate(BOX)


def _filters(page: Any) -> None:
    page.locator(".sp-open").click()
    settled(page)
    page.evaluate("() => { document.querySelector('#cs-more-filters').open = true; }")
    redrawn(page)


def _box_of(page: Any, name: str) -> Any:
    page.locator(f"[data-box-open='{name}']").first.evaluate("(b) => b.click()")
    settled(page)
    return page.locator(".mtgbox:visible")


@pytest.mark.parametrize(("width", "text", "one_line"), [(360, 1, True), (360, 2, False), (1280, 1, True)])
def test_both_mana_value_fields_are_equally_wide(visit, width: int, text: float, one_line: bool) -> None:
    page = visit("/cards", width, text, touch=width < 600)
    _filters(page)
    low, high = (_box(page.locator(f".range input[name={n}]")) for n in ("mv", "mvx"))
    assert abs(low["w"] - high["w"]) <= 1 and (low["y"] == high["y"]) is one_line, (low, high)
    if not one_line:
        assert page.locator(".range > span").is_hidden()
        assert low["mid"] < high["mid"] and abs(low["x"] - high["x"]) <= 1, (low, high)


@pytest.mark.parametrize("text", [1, 2])
def test_no_filter_field_or_button_stands_alone_on_a_phone(visit, text: float) -> None:
    page = visit("/cards", 360, text)
    _filters(page)
    whole = _box(page.locator(".cs .rowset .rows").first)["w"]
    for sel in (".cs .rows .row3 > input", ".cs .rowset .add-row"):
        got = [_box(b)["w"] for b in page.locator(sel).all() if b.is_visible()]
        assert got and all(abs(w - whole) <= 1 for w in got), (sel, got, whole)


@pytest.mark.parametrize("theme_text", [1, 2])
def test_an_open_list_never_covers_the_head_or_foot_of_the_filter_sheet(visit, theme_text: float) -> None:
    page = visit("/cards", 360, theme_text)
    _filters(page)
    field = page.locator(".cs-pick[data-picker=t] input[type=text]")
    field.click()
    page.locator(".cs-pick[data-picker=t] .opts [role=option]").first.wait_for()
    covered = page.evaluate(
        """() => { const s = document.querySelector('.sp-filters.open'), out = [];
      const at = (e) => { const r = e.getBoundingClientRect();
        return e.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)); };
      const x = s.querySelector('.sp-sheet-head button');
      const show = [...s.querySelectorAll('.sp-sheet-foot :is(a, button)')].pop();
      for (let y = 0; y <= s.scrollHeight; y += 50) {
        s.scrollTop = y; if (!at(x)) out.push('x at ' + y); if (!at(show)) out.push('show at ' + y); }
      return out; }"""
    )
    assert covered == []


def test_the_games_filter_uses_the_shared_chips(visit) -> None:
    page = visit("/cards", 1280, touch=False)
    _filters(page)
    chips = page.locator(".ui-chips:has(input[name=g])")
    assert chips.count() == 1 and chips.locator("label").count() >= 3


@pytest.mark.parametrize("path", ["/cards?q=s&view=grid", "/collection?view=grid"])
@pytest.mark.parametrize("size", ["m", "l"])
@pytest.mark.parametrize(("width", "text"), [(360, 1), (360, 2), (600, 1), (1280, 1)])
def test_the_menu_dots_stand_on_a_line_of_their_card(
    visit, path: str, size: str, width: int, text: float
) -> None:
    page = visit(path, width, text, touch=width < 1280, size=size)
    tiles = page.locator("ul.cardgrid > li, ul.collgrid > li").all()[:6]
    assert tiles
    for tile in tiles:
        dots, picture = _box(tile.locator(".kebab").first), _box(tile.locator(".pic").first)
        lines = [
            x.evaluate(LINE) for x in tile.locator(".nm > span:first-child, .nm .name, .mana, .ty").all()
        ]
        meta = _box(tile.locator(".meta").first)
        alone = dots["y"] >= max(lines) and abs(dots["x"] + dots["w"] - meta["x"] - meta["w"]) <= 1
        beside = min(abs(dots["mid"] - y) for y in lines) <= 3.5
        mana = tile.locator(".mana *")
        ends = [_box(m) for m in mana.all()]
        full = bool(ends) and max(m["x"] + m["w"] for m in ends) + dots["w"] > meta["x"] + meta["w"]
        edge = abs(dots["x"] + dots["w"] - meta["x"] - meta["w"]) <= 1
        words = tile.inner_text()
        assert beside or (alone and "//" in words) or (full and edge), (words, dots, lines)
        assert dots["y"] >= picture["y"] + picture["h"] or dots["x"] >= picture["x"] + picture["w"], dots


def test_the_tags_label_looks_like_the_other_labels(visit) -> None:
    page = visit("/collection?view=list", 1280, touch=False)
    more = page.locator("a[href*='details=']").first.get_attribute("href")
    open_page(page, page.url.split("/collection")[0] + more)
    settled(page)
    looks = page.evaluate(
        LOOKS,
        ".mtgbox .fl :is(.lbl, .field > :is(label, span:first-child), legend:not(:has(.lbl)))",
    )
    assert len(looks) >= 4 and len(set(looks)) == 1, looks


def test_the_word_copies_leads_its_number_in_the_binder_list(visit) -> None:
    for width, text in [(360, 1), (360, 2), (1280, 1)]:
        page = visit("/collection?view=list", width, text, touch=width < 600)
        for cell in page.locator("ul.colllist li .qc:visible").all()[:3]:
            word = cell.locator(".cl")
            if not word.is_visible():
                continue
            a, b = _box(word), _box(cell.locator("output"))
            assert a["y"] + a["h"] <= b["y"] + 1 or a["x"] + a["w"] <= b["x"], (width, text, a, b)


@pytest.mark.parametrize("touch", [True, False])
def test_every_watchlist_field_has_the_shared_field_around_it(visit, touch: bool) -> None:
    page = visit("/watchlist", 360 if touch else 1280, touch=touch)
    loose = page.evaluate(
        """() => [...document.querySelectorAll('.mtgbox form, .watch-page .wx-alert')]
      .flatMap((f) => [...f.querySelectorAll('input, select')])
      .filter((e) => !['hidden', 'checkbox', 'radio'].includes(e.type))
      .filter((e) => !e.closest('.field')).map((e) => e.id || e.name)"""
    )
    assert loose == []


def test_watchlist_alerts_and_sorts_say_what_they_mean() -> None:
    words = dict(watchlist_page.SORTS)
    assert words["price"] == "Price: high to low"
    assert [words[k] for k in ("d1", "d7", "d30")] == [
        f"Biggest change, {n}" for n in ("1 day", "7 days", "30 days")
    ]
    for currency, sign in [("usd", "$"), ("eur", "€"), ("", "$ or €"), ("tix", "$ or €")]:
        html = watchlist_page.alert_fields_html({}, suffix="x", currency=currency)
        assert ">Price rises above</label>" in html and ">Price falls below</label>" in html
        assert html.count(f"class='unit' id='above-x-u'>{sign}<") == 1, html
        assert html.count(f"class='unit' id='below-x-u'>{sign}<") == 1, html


def test_the_watchlist_counts_agree(site, visit) -> None:
    server, _, _ = site
    with server.db.tx() as c:
        c.execute(
            "INSERT OR IGNORE INTO watch_decks (sub, deck_id, deck_name, created_at) "
            "VALUES ('user-1', '42', 'Sample Commander Deck', 0)"
        )
        watched = sum(
            c.execute(f"SELECT COUNT(*) FROM {t} WHERE sub = 'user-1'").fetchone()[0]
            for t in ("watch_cards", "watch_decks")
        )
    page = visit("/watchlist", 1280, touch=False)
    chip = page.locator(".watch-page .ui-chips :is(a, button)", has_text=re.compile(r"^\s*All\b")).first
    title = page.locator(".watch-page h1:visible, .watch-page h2:visible", has_text="Watchlist").first
    counts = [int(re.findall(r"\d+", t.inner_text())[-1]) for t in (chip, title)]
    assert counts == [watched] * 2


def test_a_search_without_results_offers_no_view_or_size(visit) -> None:
    page = visit("/search?name=zzzz-nothing", 1280, touch=False)
    bar = page.locator("#searchform .rbar")
    assert "bare" in bar.get_attribute("class")
    for sel in (".cnt", ".segc", ".g.size"):
        assert not bar.locator(sel).first.is_visible(), sel
    empty = page.locator(".ui-empty")
    assert "No public decks match" in empty.inner_text() and "Try another name." in empty.inner_text()


@pytest.mark.parametrize(
    ("over", "hint"),
    [
        ({"name": "x"}, "Try another name."),
        ({"name": "x", "colors": "g"}, "Try another name or fewer filters."),
        ({"owner": "bob"}, "Try fewer filters."),
    ],
)
def test_the_hint_of_an_empty_deck_search_fits_the_search(over: dict[str, str], hint: str) -> None:
    query = {"name": "", "commander": "", "owner": "", "deck_format": None, "colors": ""} | over
    html = browse.search_results_html({"decks": []}, query, view="grid")
    assert "No public decks match" in html and hint in html


def test_precons_has_one_name(visit) -> None:
    page = visit("/precons", 1280, touch=False)
    assert page.locator("h1").inner_text().startswith("Precons") and "Precons" in page.title()
    assert "by set." in page.locator(".ui-head + .ui-sub").first.inner_text()


@pytest.mark.parametrize("text", [1, 2])
def test_the_new_deck_form_has_one_error_line_and_a_right_aligned_count(visit, text: float) -> None:
    page = visit("/decks/new", 360, text)
    assert page.locator(".nd-fe, .nd-under").count() == 0
    count, field = page.locator(".nd-cnt"), page.locator("input#name")
    assert count.evaluate("(e) => getComputedStyle(e).textAlign") == "right"
    c, f = _box(count), _box(field)
    assert abs((c["x"] + c["w"]) - (f["x"] + f["w"])) <= 1 and c["y"] >= f["y"] + f["h"]


@pytest.mark.parametrize("way", ["press", "keys"])
def test_the_list_button_of_the_binder_opens_the_shared_menu(site, visit, way: str) -> None:
    server, _, _ = site
    with server.db.tx() as c:
        server.app.state.gateway.prices._ensure_list(c, "user-1", "Friday wants", 0)
    page = visit("/binder?list=Friday+wants", 1280, touch=False)
    button = page.locator(".bn-listmenu > summary:visible")
    if way == "press":
        button.click()
    else:
        button.focus()
        page.keyboard.press("Enter")
    expect(page.locator(".ctxmenu[role=menu]")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator(".ctxmenu[role=menu]")).to_have_count(0)


@pytest.mark.parametrize(("width", "text"), [(360, 1), (360, 2), (673, 1), (1280, 1)])
def test_binder_tags_start_at_one_edge_with_their_menu_in_the_middle(visit, width: int, text: float) -> None:
    page = visit("/lists/btags", width, text, touch=width < 600)
    rows = page.locator(".lp-tag > .tr:not(.th)").all()
    assert len(rows) >= 2
    lefts = [_box(r.locator(".t").first)["x"] for r in rows]
    assert max(lefts) - min(lefts) <= 1, lefts
    if not (width == 360):
        for r in rows:
            assert abs(_box(r)["mid"] - _box(r.locator(".act").first)["mid"]) <= 2


@pytest.mark.parametrize(("width", "text"), [(320, 1), (360, 1), (360, 2), (1280, 1)])
def test_the_custom_card_box_names_its_back_switch_beside_its_faces(visit, width: int, text: float) -> None:
    page = visit("/lists/custom", width, text, touch=width < 600)
    box = _box_of(page, "cc-box")
    back = box.locator("[aria-controls=cc-face-b]")
    assert back.get_attribute("aria-describedby") == "cc-back-l"
    assert page.locator("#cc-back-l").inner_text() == "Has a back face"
    faces, switch = _box(back), _box(box.locator("label:has(#cc-back-l)"))
    assert 0 <= switch["y"] - (faces["y"] + faces["h"]) <= 40 * text, (faces, switch)
    for fields in box.locator(".lp-copies").all():
        seen = [_box(f)["w"] for f in fields.locator("> .field").all() if f.is_visible()]
        assert all(w >= 100 for w in seen), seen


def test_a_name_that_was_missing_is_not_reported_again_when_new_deck_is_opened_again(visit) -> None:
    page = visit("/decks", 1280, touch=False)
    page.locator("[data-box-open=new-deck], a[href='/decks/new']").first.click()
    box = page.locator(".mtgbox:visible")
    box.locator("button[type=submit]").last.click()
    expect(box.locator(".field-err")).to_have_text("Give the deck a name.")
    box.locator("[data-cancel]").first.click()
    expect(box).to_have_count(0)
    page.locator("[data-box-open=new-deck], a[href='/decks/new']").first.click()
    expect(box).to_be_visible()
    expect(box.locator(".field-err:visible, [aria-invalid]")).to_have_count(0)


def test_a_watchlist_heading_and_its_count_share_one_line(listed, visit) -> None:
    page = visit("/watchlist", 1280, touch=False)
    rows = page.locator(".tr.wgrp").all()
    assert rows
    for row in rows:
        name, count = row.locator(".gname b").evaluate(LINE), _box(row.locator(".meta"))["mid"]
        assert abs(name - count) <= 1, (name, count)


def test_the_binder_names_its_orders_like_every_other_list(visit) -> None:
    page = visit("/collection", 1280, touch=False)
    words = page.locator(".rbar .sortcw select option").all_inner_texts()
    assert words[0] == "Recently added" and all(w[-2:] in (" ↑", " ↓") for w in words[1:]), words


def test_a_card_with_two_equal_halves_is_named_once_on_its_tile(visit) -> None:
    page = visit("/cards?q=s&view=grid", 360)
    tile = page.locator("ul.cardgrid > li:has([data-card*='//'])").first
    name, _, other = (tile.locator("[data-card]").first.get_attribute("data-card") or "").partition(" // ")
    assert name and name == other
    tile.scroll_into_view_if_needed()
    tile.locator(".img-fallback").wait_for()
    spoken = tile.evaluate("(e) => [...e.querySelectorAll('[aria-label]')].map((x) => x.ariaLabel).join()")
    assert f"{name} //" not in tile.inner_text() + spoken
    assert tile.locator(".mana .sep").count() == 0
    tile.locator(".pic").click()
    title = page.locator("#cardview-title")
    title.wait_for()
    assert "//" not in title.locator("xpath=text()[1]/..").evaluate("e => e.firstChild.textContent")
