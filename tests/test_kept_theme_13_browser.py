from __future__ import annotations

import io
from collections.abc import Iterator
from typing import Any

import pytest

from .test_scan_browser import _chromium_path
from .test_suggest_browser import Server
from .waits import open_page, redrawn, settled

pytest.importorskip("playwright")
Image = pytest.importorskip("PIL.Image")

KINDS: dict[str, dict[str, Any]] = {
    "desk": {},
    "phone": {"has_touch": True, "is_mobile": True},
    "plain": {"java_script_enabled": False},
}

SPLIT_WORDS = """root => {
  const split = [];
  const walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let n = walk.nextNode(); n; n = walk.nextNode()) {
    for (const m of n.data.matchAll(/\\S+/g)) {
      const r = document.createRange();
      r.setStart(n, m.index); r.setEnd(n, m.index + m[0].length);
      if (new Set([...r.getClientRects()].map(x => Math.round(x.top))).size > 1) split.push(m[0]);
    }
  }
  return split;
}"""


class Site:
    def __init__(self, server: Server, browser: Any):
        self.server, self.browser = server, browser
        self.pages: dict[str, Any] = {}
        self.sid = server.sign_in()

    def __call__(
        self,
        html: str = "",
        *,
        size: tuple[int, int] = (1200, 800),
        root: int = 14,
        kind: str = "desk",
        path: str = "/account",
    ) -> Any:
        page = self.pages.get(kind)
        if page is None:
            ctx = self.browser.new_context(color_scheme="light", **KINDS[kind])
            ctx.add_cookies([{"name": "mtg_session", "value": self.sid, "url": self.server.base}])
            page = self.pages[kind] = ctx.new_page()
        page.set_viewport_size({"width": size[0], "height": size[1]})
        open_page(page, self.server.base + path, idle=False)
        page.evaluate(
            "([px, html]) => {"
            " document.documentElement.style.setProperty('font-size', px + 'px', 'important');"
            " if (html) document.querySelector('main').insertAdjacentHTML('afterbegin', html); }",
            [root, html],
        )
        if kind != "plain":
            redrawn(page)
        return page


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Site]:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    server = Server(tmp_path_factory.mktemp("vc09"), watchlists_enabled=True, writes_enabled=True)
    server.start()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
            yield Site(server, browser)
            browser.close()
    finally:
        server.stop()


def rect(page: Any, selector: str) -> dict[str, float]:
    return page.eval_on_selector(selector, "e => e.getBoundingClientRect().toJSON()")


def rects(page: Any, selector: str) -> list[dict[str, float]]:
    return page.eval_on_selector_all(selector, "els => els.map(e => e.getBoundingClientRect().toJSON())")


def style(page: Any, selector: str, prop: str) -> str:
    return page.eval_on_selector(selector, "(e, p) => getComputedStyle(e).getPropertyValue(p)", prop)


def pixel(page: Any, x: float, y: float) -> tuple[int, ...]:
    shot = page.screenshot(clip={"x": x, "y": y, "width": 1, "height": 1})
    return Image.open(io.BytesIO(shot)).convert("RGB").getpixel((0, 0))


def open_box(page: Any, html: str, *, wide: bool = False, title: str = "A box", box_id: str = "") -> None:
    page.evaluate(
        """([html, wide, title, id]) => {
          const body = document.createElement('div');
          body.innerHTML = html;
          const ok = window.MtgBox.button('Save', 'primary', null);
          const box = window.MtgBox.open({title, wide, body, actions: [ok]});
          if (id) box.panel.id = id;
        }""",
        [html, wide, title, box_id],
    )
    redrawn(page)
    settled(page)


def tiles(count: int, width: int) -> str:
    tile = "<div class='wdg'><span class='lab'><span class='t'>Decks</span></span><b class='big'>7</b></div>"
    return f"<div style='width:{width}px'><div class='ui-widgets' id='kept'>{tile * count}</div></div>"


def rows(page: Any) -> list[int]:
    tops: dict[int, int] = {}
    for box in rects(page, "#kept > .wdg"):
        tops[round(box["top"])] = tops.get(round(box["top"]), 0) + 1
    return [tops[top] for top in sorted(tops)]


@pytest.mark.parametrize("value", ["$1,234,567.00", "0.7.46.1234567", "Too few games to tell yet"])
def test_a_tiles_big_value_wraps_only_at_spaces_so_a_number_is_never_broken(site: Site, value: str) -> None:
    page = site(
        "<div style='width:90px'><div class='ui-widgets'><div class='wdg'>"
        f"<b class='big' id='kept'>{value} <small>cards</small></b></div></div></div>"
    )
    assert page.eval_on_selector("#kept", SPLIT_WORDS) == []


def test_a_row_narrow_in_its_own_text_size_gives_each_tile_the_whole_row(site: Site) -> None:
    page = site(tiles(3, 660), size=(890, 900))
    assert rows(page)[0] == 2
    page = site(tiles(3, 660), size=(890, 900), root=28)
    assert rows(page) == [1, 1, 1]


@pytest.mark.parametrize("width", [380, 480, 560, 640, 700, 750, 900])
def test_four_tiles_go_four_a_row_or_two_and_two_never_three_and_one(site: Site, width: int) -> None:
    page = site(tiles(4, width))
    assert rows(page) in ([4], [2, 2], [1, 1, 1, 1])


@pytest.mark.parametrize("count", [5, 9])
@pytest.mark.parametrize("width", [600, 800, 940])
def test_five_or_nine_tiles_go_three_a_row_never_four_and_one(site: Site, count: int, width: int) -> None:
    page = site(tiles(count, width))
    assert rows(page)[0] == 3 and 1 not in rows(page), rows(page)


@pytest.mark.parametrize("width", [600, 800, 940])
def test_a_last_row_of_two_tiles_keeps_the_columns_above_its_first_spanning_two(
    site: Site, width: int
) -> None:
    one, two, three, four, five = rects(site(tiles(5, width)), "#kept > .wdg")
    assert four["left"] == pytest.approx(one["left"], abs=1)
    assert four["right"] == pytest.approx(two["right"], abs=1)
    assert five["left"] == pytest.approx(three["left"], abs=1)


def test_a_tiles_side_padding_stops_at_its_100_percent_size_on_a_phone(site: Site) -> None:
    usual = float(style(site(tiles(1, 300), size=(390, 800)), "#kept > .wdg", "padding-left")[:-2])
    large = float(style(site(tiles(1, 300), size=(390, 800), root=28), "#kept > .wdg", "padding-left")[:-2])
    assert usual <= large <= 10.01


def test_an_event_names_longest_word_holds_its_column_open(site: Site) -> None:
    page = site(
        "<table class='act-table' style='width:60px'><tr><td><div class='evt'>"
        "<span class='en' id='kept'>Archidekt sign-in</span></div></td><td>"
        + "a long detail of what happened " * 6
        + "</td></tr></table>"
    )
    assert "Archidekt" not in page.eval_on_selector("#kept", SPLIT_WORDS)


def test_holding_a_card_row_selects_no_text_under_its_menu(site: Site) -> None:
    page = site(
        "<ul class='suggest-list' style='position:static;display:block'>"
        "<li role='option' data-name='Sol Ring' id='card'>Sol Ring</li>"
        "<li role='option' id='other'>Search the decks</li></ul>"
    )
    assert style(page, "#card", "user-select") == "none"
    assert style(page, "#other", "user-select") != "none"


@pytest.mark.parametrize("root", [14, 28])
def test_a_menu_row_without_an_icon_lines_its_text_up_with_the_others(site: Site, root: int) -> None:
    page = site(root=root)
    lefts = page.evaluate(
        """() => {
          const m = window.MtgMenu, add = (label) => m.item(label, 'eye', () => {});
          const plain = add('Open'), bare = add('Stay');
          bare.querySelector('svg').replaceWith(m.el('span', 'ic-slot'));
          m.open({items: [plain, bare], label: 'Menu'}, 100, 100);
          return [plain, bare].map(row => {
            const walk = document.createTreeWalker(row, NodeFilter.SHOW_TEXT);
            let n = walk.nextNode();
            while (n && !n.data.trim()) n = walk.nextNode();
            const r = document.createRange();
            r.setStart(n, n.data.search(/\\S/)); r.setEnd(n, n.data.length);
            return r.getBoundingClientRect().left;
          });
        }"""
    )
    assert lefts[1] == pytest.approx(lefts[0], abs=0.5), lefts


def test_what_a_box_hides_stays_hidden_under_the_pages_own_display_rule(site: Site) -> None:
    page = site()
    open_box(page, "<div class='files' id='shown'><a class='btn'>A</a></div>")
    page.evaluate(
        "() => document.querySelector('#shown').insertAdjacentHTML('afterend',"
        " \"<div class='files' id='gone' hidden><a class='btn'>B</a></div>\")"
    )
    assert style(page, "#shown", "display") == "flex"
    assert page.is_hidden("#gone")


def test_a_tall_boxs_header_keeps_its_height_so_nothing_is_drawn_over_its_title(site: Site) -> None:
    page = site(size=(360, 560), root=28)
    open_box(page, "<div style='height:2000px'></div>", title="Price alert: Shelob, Child of Ungoliant")
    head, title = rect(page, ".mtgbox .bh"), rect(page, ".mtgbox .bh h2")
    assert title["height"] > 90 and head["height"] >= title["height"] - 0.5, (head, title)


def test_a_boxs_scroll_shadow_shows_only_where_more_lies_beyond(site: Site) -> None:
    page = site(size=(1000, 700))
    open_box(page, "<div style='height:2000px'></div>")
    page.add_style_tag(content=".mtgbox .body{-webkit-mask-image:none!important;mask-image:none!important}")
    body = rect(page, ".mtgbox .body")
    x, top = body["left"] + body["width"] / 2, body["top"] + 1
    plain = pixel(page, x, body["top"] + body["height"] / 2)
    assert pixel(page, x, top) == plain
    page.eval_on_selector(".mtgbox .body", "e => e.scrollTop = 500")
    redrawn(page)
    assert sum(pixel(page, x, top)) < sum(plain) - 20


def test_a_boxs_top_fades_as_far_as_its_bottom_so_it_never_reads_as_cut(site: Site) -> None:
    page = site(size=(1000, 700))
    open_box(page, "<div style='height:2000px'></div>")
    page.wait_for_selector(".mtgbox .body.more-end:not(.more-start)")
    bottom = style(page, ".mtgbox .body", "mask-image")
    page.eval_on_selector(".mtgbox .body", "e => e.scrollTop = e.scrollHeight")
    page.wait_for_selector(".mtgbox .body.more-start:not(.more-end)")
    top = style(page, ".mtgbox .body", "mask-image")
    assert "100% - 35px" in bottom and "35px" in top, (top, bottom)


def test_the_colour_under_a_flowing_box_never_covers_what_the_box_holds(site: Site) -> None:
    page = site(size=(360, 560), root=28)
    open_box(
        page,
        "<div style='height:60px;background:rgb(255,0,255)' id='mark'></div>"
        "<div style='height:2000px'></div>",
    )
    page.wait_for_selector(".mtgbox-scrim.under > .mtgbox.flow")
    mark = rect(page, "#mark")
    assert pixel(page, mark["left"] + mark["width"] / 2, mark["top"] + 45) == (255, 0, 255)


def test_a_flowing_box_scrolls_as_one_with_nothing_pinned(site: Site) -> None:
    page = site(size=(360, 560), root=28)
    open_box(page, "<div style='height:2000px'></div>")
    page.wait_for_selector(".mtgbox.flow")
    body, panel = (
        page.eval_on_selector(sel, "e => [e.scrollHeight - e.clientHeight, getComputedStyle(e).overflowY]")
        for sel in (".mtgbox .body", ".mtgbox")
    )
    assert body == [0, "visible"] and panel[0] > 1000 and panel[1] == "auto", (body, panel)


def test_a_boxs_text_area_leaves_room_so_only_one_part_scrolls(site: Site) -> None:
    page = site(size=(900, 700))
    open_box(page, "<textarea rows='80'></textarea>")
    extra = page.eval_on_selector(".mtgbox .body", "e => e.scrollHeight - e.clientHeight")
    assert extra <= 1
    assert 100 < rect(page, ".mtgbox textarea")["height"] <= 350.5


def test_a_boxs_tab_keeps_its_words_on_one_line(site: Site) -> None:
    page = site()
    open_box(
        page,
        "<div style='width:90px'><div class='segc' role='tablist'>"
        "<button role='tab'>Deck files</button><button role='tab'>Other files</button></div></div>",
    )
    for tab in rects(page, ".mtgbox [role=tab]"):
        assert tab["height"] < 60, tab
    assert page.eval_on_selector(".mtgbox .segc", SPLIT_WORDS) == []
    lines = page.eval_on_selector_all(
        ".mtgbox [role=tab]",
        "els => els.map(e => { const r = document.createRange(); r.selectNodeContents(e);"
        " return new Set([...r.getClientRects()].map(x => Math.round(x.top))).size; })",
    )
    assert lines == [1, 1]


def test_a_two_line_folder_name_keeps_its_rows_full_height(site: Site) -> None:
    page = site(size=(900, 700), root=28)
    row = "<label><input type='radio' name='f'><span class='nm'>Commander decks to test later</span></label>"
    open_box(page, f"<div style='width:330px'><div class='tree'>{row * 14}</div></div>")
    heights = page.eval_on_selector_all(
        ".mtgbox .tree label", "els => els.map(e => [e.clientHeight, e.querySelector('.nm').offsetHeight])"
    )
    assert heights[0][1] > 60
    assert all(row >= name for row, name in heights), heights


def test_a_folder_list_too_narrow_for_words_beside_icons_leaves_the_icons_out(site: Site) -> None:
    row = "<label><input type='radio'><svg viewBox='0 0 24 24'></svg><span class='nm'>Decks</span></label>"
    for width, root, shown in ((900, 14, True), (320, 28, False)):
        page = site(size=(width, 700), root=root)
        open_box(page, f"<div class='tree'>{row}</div>")
        assert page.is_visible(".mtgbox .tree svg") is shown, (width, root)


@pytest.mark.parametrize("root", [14, 28])
def test_a_tall_box_starts_below_the_top_bar(site: Site, root: int) -> None:
    page = site(size=(900, 500), root=root)
    bar = rect(page, ".topbar")["bottom"]
    open_box(page, "<div style='height:2000px'></div>")
    assert rect(page, ".mtgbox")["top"] >= bar - 0.5


@pytest.mark.parametrize("root", [14, 28])
def test_a_phones_sheet_ends_above_the_bottom_bar(site: Site, root: int) -> None:
    page = site(size=(390, 740), root=root, kind="phone")
    tabs = rect(page, ".tabbar")
    assert tabs["height"] > 0
    open_box(page, "<div style='height:2000px'></div>")
    assert rect(page, ".mtgbox")["bottom"] <= tabs["top"] + 1


@pytest.mark.parametrize("box_id", ["newdeck", "newpkg"])
def test_a_short_new_deck_or_package_form_is_a_sheet_of_its_own_height(site: Site, box_id: str) -> None:
    page = site(size=(412, 900), kind="phone")
    open_box(page, "<p>Name</p>", wide=True)
    full = rect(page, ".mtgbox")["height"]
    page = site(size=(412, 900), kind="phone")
    open_box(page, "<p>Name</p>", wide=True, box_id=box_id)
    assert full > 600 and rect(page, ".mtgbox")["height"] < 300


def test_a_full_width_sheet_buttons_focus_ring_is_drawn_inside_it(site: Site) -> None:
    page = site(size=(390, 740), kind="phone")
    open_box(page, "<input type='text'>")
    page.focus(".mtgbox input")
    page.keyboard.press("Tab")
    ring = page.evaluate(
        "() => { const e = document.activeElement, s = getComputedStyle(e);"
        " return [e.textContent, s.outlineStyle, parseFloat(s.outlineOffset) + parseFloat(s.outlineWidth)]; }"
    )
    assert ring[0] == "Save" and ring[1] != "none" and ring[2] <= 0, ring


def test_an_unread_alert_row_is_only_lightly_tinted(site: Site) -> None:
    page = site(
        "<ul class='al-list'><li class='al-row unread' style='height:40px'></li>"
        "<li class='al-row' style='height:40px'></li></ul>"
        "<div id='full' style='height:40px;background:var(--orange-tint)'></div>"
    )
    unread, read = rects(page, "main .al-row")
    full = rect(page, "#full")
    tint, plain, heavy = (pixel(page, b["left"] + 100, b["top"] + 20) for b in (unread, read, full))
    far = sum(abs(a - b) for a, b in zip(heavy, plain, strict=True))
    near = sum(abs(a - b) for a, b in zip(tint, plain, strict=True))
    assert 0 < near <= far / 2, (tint, plain, heavy)


def test_the_unread_count_looks_like_a_count_tag_not_a_status(site: Site) -> None:
    page = site("<span class='bell-badge'>3 unread</span> <span class='ui-tag'>3 cards</span>")
    for prop in ("background-color", "color"):
        assert style(page, "main .bell-badge", prop) == style(page, "main .ui-tag", prop), prop


def test_the_alert_boxs_rows_are_not_pushed_in_by_the_boxs_list_indent(site: Site) -> None:
    page = site()
    open_box(page, "<div class='al-boxlist'><ul class='al-list'><li class='al-row'>A</li></ul></div>")
    frame, row = rect(page, ".mtgbox .al-boxlist"), rect(page, ".mtgbox .al-row")
    assert row["left"] - frame["left"] <= 2 and frame["right"] - row["right"] <= 2


def test_large_text_never_runs_the_top_bars_search_field_over_the_name(site: Site) -> None:
    page = site(size=(717, 900), root=28, kind="phone")
    field, window = rect(page, ".topbar .topsearch"), 717
    assert field["width"] > 0
    assert float(style(page, ".topbar .topsearch", "min-width")[:-2]) <= 0.3 * window + 0.5
    brand = rect(page, ".topbar .brand")
    assert field["left"] >= brand["right"] - 0.5 or field["top"] >= brand["bottom"] - 0.5, (brand, field)


@pytest.mark.parametrize("kind", ["plain", "desk"])
def test_the_magnifier_has_its_room_in_the_field_with_and_without_the_script(site: Site, kind: str) -> None:
    page = site(size=(1200, 800), kind=kind)
    icon, field = rect(page, ".topbar .topsearch .box > svg.i"), rect(page, ".topbar .topsearch input")
    padding = float(style(page, ".topbar .topsearch input", "padding-left")[:-2])
    assert field["left"] + padding >= icon["right"] + 3


def test_the_search_fields_side_padding_stops_so_large_text_keeps_room_for_the_hint(site: Site) -> None:
    page = site(size=(717, 900), root=28, kind="phone")
    field, icon = rect(page, ".topbar .topsearch input"), rect(page, ".topbar .topsearch .box > svg.i")
    left, right = (
        float(style(page, ".topbar .topsearch input", f"padding-{side}")[:-2]) for side in ("left", "right")
    )
    assert right <= 13.01
    assert 3 <= field["left"] + left - icon["right"] <= 10, (left, field, icon)


def test_the_search_box_grows_into_the_free_room_up_to_40rem(site: Site) -> None:
    width = rect(site(size=(1600, 800)), ".topbar .topsearch")["width"]
    assert 25 * 14 < width <= 40 * 14 + 0.5


def test_a_search_box_folded_for_lack_of_room_shows_the_magnifier(site: Site) -> None:
    page = site(size=(600, 800), kind="phone")
    assert page.is_hidden(".topbar .searchbtn") and page.is_visible(".topbar .topsearch")
    page = site(size=(600, 800), root=28, kind="phone")
    page.wait_for_selector("body.search-fold")
    assert page.is_hidden(".topbar .topsearch")
    assert page.is_visible(".topbar .searchbtn")
