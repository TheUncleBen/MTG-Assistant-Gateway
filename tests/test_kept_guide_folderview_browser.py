from __future__ import annotations

import time
from collections.abc import Callable, Iterator

import pytest

from .input_room import INPUT_ROOM
from .test_editor_browser import _link
from .test_history_page import seed_history
from .test_scan_browser import _chromium_path
from .test_suggest_browser import Server
from .waits import open_page, poll, settled, sideways, sized

pytest.importorskip("playwright")

LONG_WORD = "Archiveddecksnolongerplayedbutkeptforref"
LONG_DECK = "Golgari graveyard recursion with far too many lands for Fridays"
LONG_MEMBER = "Bartholomewthelongestnamedplaneswalkerofthemarble"

BOX = """e => { const r = e.getBoundingClientRect();
  return {x: r.left, y: r.top, w: r.width, h: r.height, r: r.right, b: r.bottom}; }"""

LINES = """e => { const r = document.createRange(); r.selectNodeContents(e);
  const tops = [...r.getClientRects()].filter(x => x.width).map(x => x.top).sort((a, b) => a - b);
  return tops.filter((t, i) => !i || t - tops[i - 1] > 8).length; }"""

BROKEN_WORDS = """e => { const out = [];
  const walk = document.createTreeWalker(e, NodeFilter.SHOW_TEXT);
  let n;
  while ((n = walk.nextNode())) {
    for (const m of n.textContent.matchAll(/\\S+/g)) {
      const range = document.createRange();
      range.setStart(n, m.index); range.setEnd(n, m.index + m[0].length);
      if (new Set([...range.getClientRects()].map(r => Math.round(r.top))).size > 1) out.push(m[0]);
    }
  }
  return out; }"""


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Server, str, str]]:
    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    server = Server(tmp_path_factory.mktemp("pages"))
    ark = server.ark
    ark.folders["alice"] = [
        {"id": 501, "name": "Commander", "private": False},
        {"id": 504, "name": LONG_WORD, "private": False},
    ]
    ark.users[LONG_MEMBER] = {"id": 990, "decks": []}
    ark.forum_threads[710001] = {"title": "Long names", "section": "General", "type": 0, "owner": LONG_MEMBER}
    ark.decks[42]["name"] = LONG_DECK
    server.start()
    seed_history(server.db, "user-1", now=int(time.time()))
    try:
        yield server, _link(server), exe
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

    def go(path: str, width: int, *, root: float = 0, scripts: bool = True):
        ctx = chromium.new_context(
            viewport={"width": width, "height": 900},
            service_workers="block",
            java_script_enabled=scripts,
        )
        opened.append(ctx)
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        page = ctx.new_page()
        open_page(page, server.base + path)
        if root:
            page.evaluate(
                sized(
                    "px => document.documentElement.style.setProperty('font-size', px + 'px', 'important')"
                ),
                root,
            )
            if scripts:
                page.evaluate("() => window.dispatchEvent(new Event('resize'))")
        if scripts:
            settled(page)
        return page

    yield go
    for ctx in opened:
        ctx.close()


def box(page, sel: str) -> dict:
    return page.locator(sel).first.evaluate(BOX)


def boxes(page, sel: str) -> list[dict]:
    return [e.evaluate(BOX) for e in page.locator(sel).all()]


def folder(name: str) -> str:
    return f"ul.folderlist .folder a:has-text('{name}')"


def test_an_open_folders_heading_is_only_as_tall_as_its_name(visit) -> None:
    page = visit("/decks?folder=501", 390)
    head, name = box(page, ".fv-head"), box(page, ".fv-head h2")
    assert head["h"] <= name["h"] + 1, (head, name)


def test_folder_tiles_share_the_whole_row_with_no_empty_track_beside_them(visit) -> None:
    page = visit("/decks?view=grid", 1280)
    row, tiles = box(page, "ul.folderlist"), boxes(page, "ul.folderlist .folder")
    assert len(tiles) == 2
    assert abs(max(t["r"] for t in tiles) - row["r"]) <= 1, (row, tiles)


def test_the_folders_menu_button_never_covers_its_name(visit) -> None:
    page = visit("/decks?view=grid", 1280)
    name = box(page, "ul.folderlist .folder:has-text('Commander') .name")
    menu = box(page, "ul.folderlist .folder:has-text('Commander') .kebab")
    assert menu["w"] > 0 and name["r"] <= menu["x"] + 1, (name, menu)


def test_folder_rows_wear_the_same_face_as_the_deck_rows_under_them(visit) -> None:
    page = visit("/decks?view=list", 1280)
    look = (
        "e => { const s = getComputedStyle(e);"
        " return [s.backgroundColor, s.borderTopWidth, s.borderTopColor]; }"
    )
    row = page.locator("ul.folderlist.list .folder a").first.evaluate(look)
    deck = page.locator("ul.decklist.list .deck a").first.evaluate(look)
    assert row == deck, (row, deck)


def test_a_folder_tile_at_large_text_keeps_its_icon_and_breaks_no_word_before_any_script_runs(visit) -> None:
    wide = visit("/decks?view=grid", 1280, scripts=False)
    assert wide.locator(folder("Commander") + " .ic").is_visible()
    page = visit("/decks?view=grid", 360, root=28, scripts=False)
    name = page.locator(folder("Commander") + " .name")
    assert page.locator(folder("Commander") + " .ic").is_visible()
    assert name.evaluate(BROKEN_WORDS) == []


def test_a_folder_names_long_word_goes_below_the_icon_instead_of_breaking(visit) -> None:
    roomy = visit("/decks?view=grid", 1280)
    assert roomy.locator(folder(LONG_WORD) + " .ic").is_visible()
    page = visit("/decks?view=grid", 800)
    page.locator(folder(LONG_WORD) + ".wide-word").wait_for(timeout=5000)
    icon, name = box(page, folder(LONG_WORD) + " .ic"), box(page, folder(LONG_WORD) + " .name")
    assert icon["w"] > 0 and icon["b"] <= name["y"] + 1, (icon, name)
    assert page.locator(folder(LONG_WORD) + " .name").evaluate(BROKEN_WORDS) == []


def test_the_new_thread_button_stands_right_on_the_line_it_wraps_onto(visit) -> None:
    page = visit("/forum/Archidekt/General", 700, root=28)
    line, button, why = box(page, ".fm-why"), box(page, ".fm-why .btn"), box(page, ".fm-why span")
    assert button["y"] >= why["b"] - 1, (button, why)
    assert abs(button["r"] - line["r"]) <= 1, (button, line)


def test_at_large_letters_a_long_members_name_breaks_inside_the_threads_table(visit) -> None:
    page = visit("/forum/Archidekt/General", 700, root=28)
    assert page.evaluate("document.documentElement.scrollWidth") <= 700
    assert (
        page.locator(".fm .ui-table a.tr", has_text="Long names").evaluate(
            "e => e.scrollWidth - e.clientWidth"
        )
        <= 1
    )


def test_last_activity_shows_who_and_when_whole_by_wrapping_in_its_column(visit) -> None:
    page = visit("/forum/Archidekt/General", 1280)
    cell = page.locator(".fm .ui-table a.tr", has_text="Long names").locator(".fm-last")
    assert LONG_MEMBER in cell.inner_text()
    plain = page.locator(".fm .ui-table a.tr", has_text="Best mana rocks?").locator(".fm-last")
    assert cell.evaluate(BOX)["h"] >= 1.8 * plain.evaluate(BOX)["h"]
    inside = cell.evaluate(
        "e => { const r = document.createRange(); r.selectNodeContents(e);"
        " const own = e.getBoundingClientRect();"
        " return [...r.getClientRects()].every(x => x.right <= own.right + 1); }"
    )
    assert inside and cell.evaluate("e => e.scrollWidth <= e.clientWidth + 1")


def test_on_a_phone_a_threads_date_stays_on_the_line_with_its_replies(visit) -> None:
    page = visit("/forum/Archidekt/General", 390)
    sub = page.locator(".fm .ui-table a.tr", has_text="Best mana rocks?").locator(".sub")
    when = sub.locator(".fm-when").evaluate(BOX)
    replies = sub.locator("span", has_text="repl").last.evaluate(BOX)
    assert abs(when["y"] - replies["y"]) <= 3 and when["x"] >= replies["r"], (when, replies)


def test_guide_parts_list_two_topics_a_row_only_where_no_title_gets_squeezed(visit) -> None:
    columns = "u => new Set([...u.children].map(li => Math.round(li.getBoundingClientRect().left))).size"
    wide = visit("/guide", 1280)
    assert max(u.evaluate(columns) for u in wide.locator(".gcontents .gtoc").all()) == 2
    page = visit("/guide", 800)
    squeezed = [a.inner_text() for a in page.locator(".gcontents .gtoc a").all() if a.evaluate(LINES) != 1]
    assert squeezed == []


def test_at_very_large_text_on_a_320_px_phone_the_topics_drop_their_icons_and_none_spills(visit) -> None:
    normal = visit("/guide", 320)
    assert normal.locator(".gtoc a svg").first.is_visible()
    page = visit("/guide", 320, root=35)
    spilled = page.evaluate(
        "() => [...document.querySelectorAll('.gtoc a')].filter(a => { const own = a.getBoundingClientRect();"
        " const r = document.createRange(); r.selectNodeContents(a);"
        " return [...r.getClientRects()].some(x => x.right > own.right + 1); }).map(a => a.textContent)"
    )
    broken = [w for a in page.locator(".gtoc a").all() for w in a.evaluate(BROKEN_WORDS)]
    assert spilled == [] and broken == [], (spilled, broken)


def test_a_long_topic_heading_wraps_under_its_icon_on_a_narrow_phone(visit) -> None:
    page = visit("/guide/how-organise", 320, root=28)
    icon = box(page, ".gmain .ui-head h1 svg")
    lines = page.locator(".gmain .ui-head h1").evaluate(
        "h => { const r = document.createRange(); r.selectNodeContents(h.lastChild);"
        " return [...r.getClientRects()].map(x => [x.left, x.top]); }"
    )
    assert len(lines) >= 2
    assert min(left for left, _ in lines) < icon["x"] + icon["w"] / 2, (lines, icon)


def test_previous_and_next_take_a_row_each_on_a_phone_so_titles_are_not_squeezed(visit) -> None:
    wide = visit("/guide/how-organise", 1280)
    first, second = boxes(wide, ".gturn .btn")
    assert abs(first["y"] - second["y"]) <= 1
    page = visit("/guide/how-organise", 390)
    turn = box(page, ".gturn")
    first, second = boxes(page, ".gturn .btn")
    assert second["y"] >= first["b"] - 1, (first, second)
    assert first["w"] >= turn["w"] - 1 and second["w"] >= turn["w"] - 1, (turn, first, second)


def test_a_very_narrow_turn_button_puts_its_arrow_on_a_row_apart_from_the_words(visit) -> None:
    for width, root, apart in ((1280, 0, False), (280, 32, True)):
        page = visit("/guide/how-organise", width, root=root)
        for button in page.locator(".gturn .btn").all():
            arrow = button.locator("svg").evaluate(BOX)
            words = button.locator("span").evaluate(BOX)
            below = arrow["y"] >= words["b"] - 1 or words["y"] >= arrow["b"] - 1
            assert below is apart, (width, arrow, words)


def test_links_inside_the_guides_sentences_wear_the_texts_colour_underlined(visit) -> None:
    page = visit("/guide/tut-start", 1280)
    link = page.locator(".gmain li a:not([class])").first
    seen = link.evaluate(
        "a => [getComputedStyle(a).color, getComputedStyle(a.closest('li')).color,"
        " getComputedStyle(a).textDecorationLine]"
    )
    assert seen[0] == seen[1] and seen[2] == "underline", seen


def test_a_long_word_in_a_step_breaks_instead_of_pushing_the_page_sideways(visit) -> None:
    page = visit("/guide/tut-link", 320, root=28)
    assert page.locator(".guide .ui-steps li").count() > 0
    page.locator(".guide .ui-steps li > *").first.evaluate(
        "e => e.append(' archidekt.com/decks/with-a-very-long-address-in-one-word')"
    )
    settled(page)
    poll(page, lambda: sideways(page) == 0, timeout=5000)


def test_a_narrow_guide_table_names_each_cells_column_on_screen_but_not_to_screen_readers(visit) -> None:
    page = visit("/guide/ref-keys", 390)
    cell = page.locator(".guide td[data-label]").first
    label = cell.get_attribute("data-label")
    assert label in cell.evaluate("e => getComputedStyle(e, '::before').content")
    assert cell.evaluate("e => getComputedStyle(e, '::before').display") == "block"
    heard = page.locator(".guide table").first.aria_snapshot()
    said = [line for line in heard.splitlines() if "cell " in line and f'"{label} ' in line]
    assert cell.inner_text().strip() and said == [], heard


def test_at_large_text_the_contents_column_gives_way_so_the_topic_keeps_twice_its_room(visit) -> None:
    page = visit("/guide/how-organise", 1280, root=28)
    side, main = box(page, ".gside"), box(page, ".gmain")
    assert side["w"] > 0 and main["y"] >= side["y"] + side["h"] and main["w"] == side["w"], (side, main)


def test_the_narrow_contents_columns_search_hint_stays_whole_even_with_wider_letter_spacing(visit) -> None:
    page = visit("/guide/how-organise", 900, root=28)
    page.add_style_tag(content=".gside input{letter-spacing:.12em !important}")
    room, hint = page.locator(".gside .ui-search > input").evaluate(
        "i => { const s = getComputedStyle(i), c = document.createElement('canvas').getContext('2d');"
        " c.font = s.fontStyle + ' ' + s.fontWeight + ' ' + s.fontSize + ' ' + s.fontFamily;"
        " c.letterSpacing = s.letterSpacing;"
        " return [" + INPUT_ROOM + "(i),"
        " c.measureText(i.placeholder).width]; }"
    )
    assert hint > 0 and room >= hint, (room, hint)


def test_a_choice_that_takes_two_lines_does_not_make_its_filter_taller_than_the_others(visit) -> None:
    page = visit("/history?deck_id=42", 390)
    fields = boxes(page, ".ui-tools.n3 .msel-btn")
    assert len(fields) == 3
    assert page.locator(".ui-tools.n3 .msel-btn .msel-txt", has_text="Golgari").evaluate(LINES) == 2
    assert max(f["h"] for f in fields) - min(f["h"] for f in fields) <= 0.5, fields
