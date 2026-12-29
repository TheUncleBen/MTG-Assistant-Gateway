from __future__ import annotations

import copy
import re
import time
from collections.abc import Iterator

import pytest

from mtg_gateway import ui

from .test_printing_picker_browser import Server, _chromium
from .test_scan_browser import _chromium_path
from .waits import open_page, page_ready, sized

pytest.importorskip("playwright")

ONE_WORD = "Asmoranomardicadaistinaculdacar"
MANY_WORDS = "Okiri, Belligerent Bannerkeeper of the Winter Marble Garden"
NAMES = ("Sol Ring", MANY_WORDS, ONE_WORD, "Forest", "Sol Talisman", "Island")
RED = "rgb(200, 30, 40)"
CARD = "<svg xmlns='http://www.w3.org/2000/svg' width='63' height='88'><rect width='63' height='88'/></svg>"

FRAMES = "() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(() => r())))"

BOX = """e => { const r = e.getBoundingClientRect();
  return {x: r.left, y: r.top, w: r.width, h: r.height, r: r.right, b: r.bottom}; }"""


def _seed(server: Server) -> None:
    ark = server.ark
    wanted = ("Sol Ring", "frc", "21")
    pictured = next(c for c in server.sf.cards if (c["name"], c["set"], c["collector_number"]) == wanted)
    ark.collection_tag_lists["alice"] = {
        301: {"id": 301, "name": "trade", "color": "#c81e28"},
        302: {"id": 302, "name": "plain", "color": ""},
    }
    for i, name in enumerate(NAMES):
        ark.next_coll_id += 1
        card = copy.deepcopy(ark.printing((9003, 5011, 5007, 9005, 9008)[i % 5]))
        card["oracleCard"]["name"] = name
        card["uid"] = pictured["id"]
        body = {"quantity": 2, "condition": 2, "language": 7 if i else 1, "purchasePrice": None}
        row = ark._collection_row(ark.next_coll_id, card, body)
        row["createdAt"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - i * 86400))
        if i == 3:
            row["tags"] = [301, 302]
        ark.collections.setdefault("alice", {})[row["id"]] = row
    ark.next_coll_id += 1
    card = copy.deepcopy(ark.printing(9003))
    card["oracleCard"]["name"] = "Opt"
    row = ark._collection_row(ark.next_coll_id, card, {"quantity": 1, "condition": 1, "modifier": "Foil"})
    row["createdAt"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 30 * 86400))
    ark.collections["alice"][row["id"]] = row


def _context(browser, server: Server, sid: str, width: int, scripts: bool = True):
    kw = {"has_touch": True, "is_mobile": True} if width < 900 else {}
    ctx = browser.new_context(
        viewport={"width": width, "height": 900}, service_workers="block", java_script_enabled=scripts, **kw
    )
    ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
    ctx.route(
        re.compile(r"https://cards\.scryfall\.io/.*"),
        lambda route: route.fulfill(status=200, content_type="image/svg+xml", body=CARD),
    )
    return ctx


@pytest.fixture(scope="module")
def chromium() -> Iterator[object]:
    from playwright.sync_api import sync_playwright

    _chromium()
    path = _chromium_path()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=path, args=["--no-sandbox"])
        yield browser
        browser.close()


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory, chromium) -> Iterator[tuple[Server, str]]:
    server = Server(tmp_path_factory.mktemp("binder"))
    server.start()
    try:
        sid = server.sign_in_and_link()
        _seed(server)
        ctx = _context(chromium, server, sid, 1280)
        page = ctx.new_page()
        open_page(page, f"{server.base}/collection")
        with page.expect_navigation(wait_until="load"):
            page.locator(".wdg button", has_text="Work it out now").click()
        page_ready(page, idle=True)
        ctx.close()
        yield server, sid
    finally:
        server.stop()


@pytest.fixture
def visit(site, chromium) -> Iterator[object]:
    server, sid = site
    opened = []

    def go(path: str, width: int, *, text: int = 100, size: str = "", scripts: bool = True):
        ctx = _context(chromium, server, sid, width, scripts)
        opened.append(ctx)
        page = ctx.new_page()
        open_page(page, server.base + path)
        if size:
            page.evaluate("s => { document.documentElement.dataset.cardSize = s; }", size)
        if text != 100:
            page.evaluate(
                sized("t => document.documentElement.style.setProperty('font-size', t + '%', 'important')"),
                text,
            )
        if scripts:
            page.evaluate("() => window.dispatchEvent(new Event('resize'))")
            page.evaluate(FRAMES)
            page.evaluate(FRAMES)
        return page

    yield go
    for ctx in opened:
        ctx.close()


def box(page, sel: str) -> dict:
    return page.locator(sel).first.evaluate(BOX)


def tile(name: str) -> str:
    return f"ul.collgrid > li.cc[data-name='{name.lower()}']"


def row(name: str) -> str:
    return f"ul.colllist > li.row[data-name='{name.lower()}']"


def overlap(a: dict, b: dict) -> bool:
    return a["x"] < b["r"] - 1 and b["x"] < a["r"] - 1 and a["y"] < b["b"] - 1 and b["y"] < a["b"] - 1


WHOLE_WORDS = """e => { const bad = [];
  const walk = document.createTreeWalker(e, NodeFilter.SHOW_TEXT);
  let n;
  while ((n = walk.nextNode())) {
    for (const m of n.textContent.matchAll(/[A-Za-z]+/g)) {
      const range = document.createRange();
      range.setStart(n, m.index); range.setEnd(n, m.index + m[0].length);
      if (range.getClientRects().length > 1) bad.push(m[0]);
    }
  }
  return bad; }"""


def test_the_value_tiles_button_wraps_its_words_inside_itself_at_large_text(visit) -> None:
    page = visit("/collection", 320, text=200)
    page.locator("label.glance-lbl").click()
    buttons = page.locator(".collection .ui-widgets .wdg .go .btn:visible")
    assert buttons.count()
    for i in range(buttons.count()):
        seen = buttons.nth(i).evaluate(
            "b => ({inside: b.scrollWidth <= b.clientWidth + 1, right: b.getBoundingClientRect().right,"
            " tile: b.closest('.wdg').getBoundingClientRect().right})"
        )
        assert seen["inside"] and seen["right"] <= seen["tile"] + 1, seen


MORE = ".collection .ui-head .acts details.colmore"
ADD = ".collection .ui-head .acts > .btn"


@pytest.mark.parametrize("width", [390, 700, 1280])
def test_more_ends_the_heads_row_after_add_cards_on_every_screen(visit, width: int) -> None:
    page = visit("/collection", width)
    add, more = box(page, ADD), box(page, MORE)
    assert abs(add["y"] - more["y"]) < 4 and more["x"] >= add["r"], (add, more)


def test_on_a_phone_add_cards_takes_the_row_and_more_ends_it(visit) -> None:
    page = visit("/collection", 390)
    acts, add, more = box(page, ".collection .ui-head .acts"), box(page, ADD), box(page, MORE)
    assert add["x"] == pytest.approx(acts["x"], abs=1) and more["r"] == pytest.approx(acts["r"], abs=1)
    assert more["x"] - add["r"] <= 10 and add["w"] > 2 * more["w"], (add, more)


def test_where_more_wraps_under_add_cards_it_fills_its_own_line_even_before_scripts(visit) -> None:
    page = visit("/collection", 320, text=200, scripts=False)
    acts, add, more = box(page, ".collection .ui-head .acts"), box(page, ADD), box(page, MORE)
    assert more["y"] >= add["b"], (add, more)
    assert more["w"] == pytest.approx(acts["w"], abs=1), (acts, more)
    assert box(page, MORE + " > summary")["w"] == pytest.approx(acts["w"], abs=1)


def test_a_tags_dot_shows_the_tags_colour_and_grey_only_without_one(visit) -> None:
    page = visit("/collection?view=grid", 1280)
    dots = page.evaluate(
        """() => { const probe = document.createElement('i');
        probe.style.color = 'var(--text-muted)'; document.body.appendChild(probe);
        const out = {muted: getComputedStyle(probe).color};
        document.querySelectorAll('ul.collgrid .tagrow .pill.tag').forEach(p => {
          out[p.textContent.trim()] = getComputedStyle(p.querySelector('.sw')).backgroundColor; });
        probe.remove(); return out; }"""
    )
    assert dots["trade"] == RED and dots["plain"] == dots["muted"] != RED, dots


def test_a_tag_to_tick_in_a_cards_details_box_stays_one_centred_chip_row(visit) -> None:
    page = visit("/collection", 1280)
    rid = page.locator(tile("Forest")).get_attribute("data-id")
    open_page(page, page.url.split("/collection")[0] + f"/collection?details={rid}")
    chip = page.locator(".mtgbox label.tagck:visible").first
    chip.wait_for()
    page.evaluate(FRAMES)
    seen = chip.evaluate(
        "l => { const m = e => { const r = e.getBoundingClientRect(); return r.top + r.height / 2; };"
        " return {chip: m(l), tick: m(l.querySelector('input')), name: m(l.querySelector('.t'))}; }"
    )
    assert seen["name"] == pytest.approx(seen["chip"], abs=3), seen
    assert seen["tick"] == pytest.approx(seen["chip"], abs=3), seen


@pytest.mark.parametrize("text", [100, 200])
def test_a_notices_close_button_stays_44px_wide_whatever_the_text_size(visit, text: int) -> None:
    page = visit("/collection?ok=added", 390, text=text)
    assert box(page, "#col-notes .notice .nx")["w"] == pytest.approx(44, abs=0.5)


@pytest.mark.parametrize("width", [390, 1280])
def test_a_notices_whole_body_is_a_44px_tap_target_that_leaves_the_strip_no_taller(visit, width: int) -> None:
    page = visit("/collection", width)
    close = "<button type='button' class='nx' aria-label='Close'></button>"
    words = "2 cards you added aren\u2019t shown in this order. <span class='u'>Show them first</span>"
    linked = ui.notice(f"{close}<a class='nt' href='/collection'>{words}</a>", "info", html=True)
    plain = ui.notice(f"{close}<div class='nt'>{words}</div>", "info", html=True)
    page.evaluate("h => { document.getElementById('col-notes').innerHTML = h; }", linked + plain)
    page.evaluate(FRAMES)
    strips = page.locator("#col-notes .notice")
    linked_box, plain_box = strips.nth(0).evaluate(BOX), strips.nth(1).evaluate(BOX)
    body = box(page, "#col-notes a.nt")
    assert body["h"] >= 44, body
    assert linked_box["h"] <= max(plain_box["h"], body["h"]) + 1, (linked_box, plain_box, body)
    assert body["y"] >= linked_box["y"] - 1 and body["b"] <= linked_box["b"] + 1


@pytest.mark.parametrize("width", [390, 1280])
def test_a_cards_whole_name_shows_wrapping_and_never_cut(visit, width: int) -> None:
    page = visit("/collection?view=grid", width)
    seen = page.locator(tile(MANY_WORDS) + " .name").evaluate(
        "n => ({fits: n.scrollWidth <= n.clientWidth + 1 && n.scrollHeight <= n.clientHeight + 1,"
        " lines: n.getBoundingClientRect().height / parseFloat(getComputedStyle(n).lineHeight)})"
    )
    assert seen["fits"] and seen["lines"] > 1.5, seen


def test_the_steppers_of_a_row_of_tiles_line_up_whatever_a_tiles_tags(visit) -> None:
    page = visit("/collection?view=grid", 1280)
    tiles = page.locator("ul.collgrid > li.cc").evaluate_all(
        "els => els.map(li => ({y: li.getBoundingClientRect().top,"
        " step: li.querySelector('.act').getBoundingClientRect().top,"
        " meta: [...li.querySelector('.meta').children].reduce("
        "   (b, c) => Math.max(b, c.getBoundingClientRect().bottom), 0)}))"
    )
    first = [t for t in tiles if abs(t["y"] - tiles[0]["y"]) < 2]
    assert len(first) >= 4 and max(t["meta"] for t in first) - min(t["meta"] for t in first) > 10, first
    assert max(t["step"] for t in first) - min(t["step"] for t in first) < 1, first


@pytest.mark.parametrize("size", ["s", ""], ids=["size-s", "size-m"])
def test_a_narrow_phone_shows_two_binder_tiles_a_row_at_s_and_m(visit, size: str) -> None:
    page = visit("/collection?view=grid", 320, size=size)
    tiles = page.locator("ul.collgrid > li.cc").evaluate_all(
        "els => els.slice(0, 3).map(li => li.getBoundingClientRect().top)"
    )
    assert tiles[0] == pytest.approx(tiles[1], abs=1) and tiles[2] > tiles[0] + 50, tiles


def test_with_one_tile_a_row_the_picture_keeps_the_width_it_has_two_a_row(visit) -> None:
    page = visit("/collection?view=grid", 320, text=200)
    grid = box(page, "ul.collgrid")
    first, pic = box(page, tile("Sol Ring")), box(page, tile("Sol Ring") + " > .pic")
    assert page.locator(tile("Sol Ring") + " .pic .ph").count() == 0
    assert first["w"] == pytest.approx(grid["w"], abs=1), (grid, first)
    small = visit("/collection?view=grid", 320)
    assert box(small, tile("Sol Ring"))["w"] < box(small, "ul.collgrid")["w"] / 2
    assert pic["w"] == pytest.approx(box(small, tile("Sol Ring") + " > .pic")["w"], abs=2), (first, pic)


def test_beside_the_hidden_tick_box_a_name_starts_in_line_with_the_lines_under_it(visit) -> None:
    page = visit("/collection?view=grid&q=Sol+Ring", 1280)
    assert "wide-word" not in page.locator(tile("Sol Ring") + " .nm").get_attribute("class")
    assert not page.locator(tile("Sol Ring") + " .chk").is_visible()
    name, under = box(page, tile("Sol Ring") + " .name"), box(page, tile("Sol Ring") + " .ty")
    assert name["x"] == pytest.approx(under["x"], abs=1), (name, under)


def test_while_selecting_on_a_phone_the_name_has_its_row_and_tick_and_menu_go_under_it(visit) -> None:
    page = visit("/collection?view=grid", 375)
    page.locator(".col-select").click()
    page.locator(".collection.selecting").wait_for()
    page.evaluate(FRAMES)
    for card in ("Sol Ring", "Forest"):
        meta, name = box(page, tile(card) + " .meta"), box(page, tile(card) + " .name")
        tick, menu = box(page, tile(card) + " .chk"), box(page, tile(card) + " .kebab")
        assert name["w"] == pytest.approx(meta["w"], abs=2), (card, meta, name)
        assert tick["y"] >= name["b"] - 1 and (menu["y"] + menu["b"]) / 2 >= name["b"], (
            card,
            name,
            tick,
            menu,
        )


TEXT_RECTS = """e => { const range = document.createRange(); range.selectNodeContents(e);
  return [...range.getClientRects()].filter(r => r.width > 1).map(r =>
    ({x: r.left, y: r.top, r: r.right, b: r.bottom})); }"""


@pytest.mark.parametrize("width,text", [(320, 100), (375, 200), (360, 100)])
def test_the_type_line_flows_around_the_menu_and_never_runs_under_it(visit, width: int, text: int) -> None:
    page = visit("/collection?view=grid", width, text=text)
    under = []
    for card in NAMES:
        menu = box(page, tile(card) + " .kebab")
        for line in page.locator(tile(card) + " .ty").evaluate(TEXT_RECTS):
            if overlap(line, menu):
                under.append((card, line, menu))
    assert under == []


def test_the_stepper_and_menu_of_a_list_row_fit_one_line_on_a_320px_phone_at_double_text(visit) -> None:
    page = visit("/collection?view=list", 320, text=200)
    minus, menu = box(page, row("Sol Ring") + " form.qty button"), box(page, row("Sol Ring") + " .kebab")
    stepper = box(page, row("Sol Ring") + " form.qty")
    assert minus["w"] == pytest.approx(menu["w"], abs=1), (minus, menu)
    assert not overlap(stepper, menu), (stepper, menu)


@pytest.mark.parametrize("text", [100, 200])
def test_the_list_folds_by_its_own_width_in_rem_so_it_never_scrolls_sideways(visit, text: int) -> None:
    page = visit("/collection?view=list&q=Sol+Ring", 1280, text=text)
    assert page.locator("ul.colllist:not(.noprice) .row:not(.wide-word)").count() == 1
    seen = page.evaluate(
        "() => ({over: document.documentElement.scrollWidth - innerWidth,"
        " list: document.querySelector('ul.colllist').scrollWidth"
        "   - document.querySelector('ul.colllist').clientWidth,"
        " name: Math.min(...[...document.querySelectorAll('ul.colllist .row .cardc > .tx')]"
        "   .map(t => t.getBoundingClientRect().width)),"
        " rem: parseFloat(getComputedStyle(document.documentElement).fontSize)})"
    )
    assert seen["over"] <= 0 and seen["list"] <= 1, seen
    assert seen["name"] >= 15 * seen["rem"], seen


def test_on_a_phone_the_names_column_is_not_squeezed_by_the_narrower_tables_three(visit) -> None:
    page = visit("/collection?view=list&q=Sol+Ring", 360)
    whole, cell = box(page, row("Sol Ring")), box(page, row("Sol Ring") + " .cardc")
    menu = box(page, row("Sol Ring") + " .kebab")
    assert cell["w"] >= whole["w"] - menu["w"] - 48, (whole, cell, menu)


def under_picture(page, name: str) -> bool:
    return box(page, row(name) + " .cardc > .tx")["y"] >= box(page, row(name) + " .thumbbtn")["b"] - 1


def test_in_a_narrow_list_the_name_goes_under_the_picture_across_the_whole_cell(visit) -> None:
    page = visit("/collection?view=list&q=Opt", 320)
    assert "wide-word" not in page.locator(row("Opt")).get_attribute("class")
    cell, words = box(page, row("Opt") + " .cardc"), box(page, row("Opt") + " .cardc > .tx")
    assert under_picture(page, "Opt")
    assert words["w"] == pytest.approx(cell["w"], abs=1), (cell, words)


def test_a_row_whose_longest_word_does_not_fit_beside_the_menu_stacks_and_its_list_with_it(visit) -> None:
    alone = visit("/collection?view=list&q=Opt", 360)
    assert not under_picture(alone, "Opt")
    listed = visit("/collection?view=list", 360)
    assert under_picture(listed, ONE_WORD) and under_picture(listed, "Opt")
    assert listed.locator(row(ONE_WORD) + " .name").evaluate(WHOLE_WORDS) == []


def test_the_csv_help_table_scrolls_rather_than_splitting_a_word(visit) -> None:
    page = visit("/collection", 320, text=200)
    page.locator("details.csvhelp > summary").click()
    page.evaluate(FRAMES)
    assert page.locator(".csvhelp td").count()
    assert page.locator(".csvhelp table").evaluate(WHOLE_WORDS) == []
    assert page.locator(".csvhelp .tbl").evaluate("t => t.scrollWidth > t.clientWidth")


def test_a_page_too_narrow_for_two_search_tiles_shows_one_a_row(visit) -> None:
    page = visit("/cards?q=sol", 375, text=200)
    grid, first = box(page, ".cardgrid"), box(page, ".cardgrid .cc")
    assert first["w"] == pytest.approx(grid["w"], abs=1), (grid, first)


def test_on_a_narrow_tile_the_watch_pill_is_its_icon_with_its_words_kept_for_readers(visit) -> None:
    page = visit("/cards?q=sol", 375)
    tiles = page.locator(".cardgrid .cc")
    assert tiles.nth(0).evaluate("e => e.getBoundingClientRect().top") == pytest.approx(
        tiles.nth(1).evaluate("e => e.getBoundingClientRect().top"), abs=1
    )
    pill = page.locator(".cardgrid .wbtn").first
    words = pill.locator("span").evaluate(BOX)
    assert words["w"] <= 1 and words["h"] <= 1, words
    assert pill.locator("span").inner_text().strip()
    assert pill.evaluate(BOX)["w"] <= 45
