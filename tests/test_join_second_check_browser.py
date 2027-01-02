from __future__ import annotations

import re
from pathlib import Path

import pytest

from .test_overflow_sweep_browser import server  # noqa: F401
from .test_pictures_and_tiles_browser import _open, screen  # noqa: F401
from .ui_matrix import TEXT_SCALE
from .waits import redrawn, resize, settled, sized

pytest.importorskip("playwright")

LONG = """() => { const n = document.querySelectorAll('.cardgrid .nm > span:first-child')[1];
  n.textContent = 'The Very Long Winded Name of a Card That Takes Many Lines'; }"""
TILES = """() => { const at = (e) => e.getBoundingClientRect(), mid = (r) => (r.top + r.bottom) / 2;
  return [...document.querySelectorAll('.cardgrid .cc')].map((li) => {
    const box = at(li), k = at(li.querySelector('.kebab'));
    const cost = li.querySelector('.mana'), pips = cost && cost.children.length ? at(cost.children[0]) : null;
    return { top: Math.round(box.top), type: at(li.querySelector('.ty')).top,
      add: at(li.querySelector('.add')).top,
      cost: pips && pips.top, trail: li.querySelector('.kebab').matches('.ww-trail'),
      right: box.right - k.right, beside: pips && Math.abs(mid(k) - mid(pips)) }; }); }"""


@pytest.mark.parametrize("size", ["s", "m", "l"])
@pytest.mark.parametrize("width,text", [(360, 1), (720, 2), (1280, 1), (1280, 2)])
def test_tiles_of_a_row_are_level(screen, server, size: str, width: int, text: int) -> None:  # noqa: F811
    server.db.set_pref("user-1", "card.size", size)
    page = screen("laptop")
    resize(page, {"width": width, "height": 900})
    _open(page, server.base, "/cards?q=s")
    if text == 2:
        page.evaluate(TEXT_SCALE, 2)
        redrawn(page)
    page.evaluate(LONG)
    redrawn(page)
    redrawn(page)
    tiles, rows = page.evaluate(TILES), {}
    for tile in tiles:
        rows.setdefault(tile["top"], []).append(tile)
    for row in rows.values():
        for part in ("type", "add", "cost"):
            seen = [t[part] for t in row if t[part] is not None] or [0]
            assert max(seen) - min(seen) <= 1, (part, row)
    trails = [t for t in tiles if t["trail"]]
    assert trails or text == 1
    assert all(abs(t["right"]) <= 1 for t in trails), trails
    assert all(t["beside"] <= 4 for t in trails if t["beside"] is not None), trails


def test_the_viewer_shows_the_cost_of_a_card_with_one_name_twice_once(screen, server) -> None:  # noqa: F811
    page = screen("laptop")
    _open(page, server.base, "/cards?q=s")
    seen = {}
    for name, cost in (
        ("A // A", " // ".join(["{4}{G}{U}"] * 2)),
        ("A // B", " // ".join(["{4}{G}{U}", "{2}{R}"])),
    ):
        page.evaluate(
            """([name, mana]) => { const p = document.querySelector('.cardgrid .pic');
              p.dataset.card = name; p.dataset.mana = mana; }""",
            [name, cost],
        )
        page.locator(".cardgrid .pic").first.click()
        title = page.locator(".cardview h3").first
        title.wait_for()
        settled(page)
        seen[name] = title.locator(".pip").count()
        page.keyboard.press("Escape")
        page.locator(".cardview:visible").wait_for(state="detached")
    assert seen == {"A // A": 3, "A // B": 5}


SCROLL = """() => [...document.querySelectorAll('.deckview.scroll .cards')]
  .map((row) => [...row.querySelectorAll('.ph')].filter((b) => b.fitKey)
    .map((b) => parseFloat(b.style.getPropertyValue('--words')) || 1)).filter((r) => r.length > 1)"""


def test_one_giant_word_does_not_shrink_the_names_of_its_row(screen, server) -> None:  # noqa: F811
    server.db.set_pref("user-1", "card.size", "s")
    page = screen("phone")
    resize(page, {"width": 360, "height": 800})
    _open(page, server.base, "/decks/42?view=scroll")
    page.evaluate(sized("(px) => { document.documentElement.style.fontSize = px + 'px' }"), 28)
    redrawn(page)
    redrawn(page)
    before = page.evaluate(SCROLL)[0]
    page.evaluate(
        """() => { const ph = [...document.querySelectorAll('.deckview.scroll .cards')]
            .map((r) => [...r.querySelectorAll('.ph')].filter((b) => b.fitKey)).find((r) => r.length > 1)[0];
          const walk = document.createTreeWalker(ph, NodeFilter.SHOW_TEXT); let t = walk.nextNode();
          while (t && !t.data.trim()) t = walk.nextNode();
          t.data = 'Asmoranomardicadaistinaculdacar'; ph.fitKey = ''; dispatchEvent(new Event('resize')); }"""
    )
    page.evaluate(sized("(px) => { document.documentElement.style.fontSize = px + 'px' }"), 28.01)
    redrawn(page)
    redrawn(page)
    after = page.evaluate(SCROLL)[0]
    assert max(before) <= 1 and after[0] > 1, (before, after)
    assert max(after[1:]) <= max(before) + 0.01 < 1, (before, after)


@pytest.mark.parametrize(
    "width,height", [(1000, 1000), (1280, 900), (1280, 1000), (1280, 1100), (1280, 1200)]
)
def test_the_printings_picture_grows_with_the_window(screen, server, width: int, height: int) -> None:  # noqa: F811
    page = screen("laptop")
    resize(page, {"width": width, "height": height})
    _open(page, server.base, "/decks/42")
    page.evaluate("() => { MtgPrintPick.open({name: 'Sol Ring', onPick() {}}) }")
    page.locator(".pptile").first.click()
    page.wait_for_selector(".ppbig")
    page.evaluate(sized("(px) => { document.documentElement.style.fontSize = px + 'px' }"), 28)
    redrawn(page)
    got = page.evaluate(
        """() => { const at = (q) => document.querySelector(q).getBoundingClientRect(), p = at('.ppbig'),
            a = at('.ppacts'), i = document.createRange();
          i.selectNodeContents(document.querySelector('.ppinfo h3'));
          return { w: p.width, h: p.height, aside: i.getBoundingClientRect().left - p.right,
            above: a.top - p.bottom, seen: innerHeight - a.bottom }; }"""
    )
    assert abs(got["h"] - got["w"] * 1.4) <= 2 and got["aside"] >= 8 and got["seen"] >= 0, got
    assert got["above"] >= 0, got
    assert got["w"] >= max(130, min((height - 820) * 5 / 7, 180)) - 2, got


@pytest.mark.parametrize("width,height", [(900, 760), (960, 760), (1280, 800)])
def test_the_printings_picture_of_a_low_window_does_not_grow_with_the_text(
    screen,  # noqa: F811
    server,  # noqa: F811
    width: int,
    height: int,
) -> None:
    page = screen("laptop")
    resize(page, {"width": width, "height": height})
    _open(page, server.base, "/decks/42")
    page.evaluate("() => { MtgPrintPick.open({name: 'Sol Ring', onPick() {}}) }")
    page.locator(".pptile").first.click()
    page.wait_for_selector(".ppbig")
    small = page.locator(".ppbig").bounding_box()
    page.evaluate(TEXT_SCALE, 2)
    redrawn(page)
    large = page.locator(".ppbig").bounding_box()
    assert abs(small["width"] - large["width"]) <= 1 and abs(small["height"] - large["height"]) <= 1


@pytest.mark.parametrize(
    "width,height,least",
    [(1700, 1000, 125), (1700, 1080, 180), (1760, 1080, 180), (1800, 1080, 245), (1920, 1080, 245)],
)
def test_a_printing_with_one_button_keeps_its_picture_at_large_text(
    screen,  # noqa: F811
    server,  # noqa: F811
    width: int,
    height: int,
    least: int,
) -> None:
    page = screen("laptop")
    resize(page, {"width": width, "height": height})
    _open(page, server.base, "/decks/42")
    page.evaluate("() => { MtgPrintPick.open({name: 'Sol Ring', onPick() {}}) }")
    page.locator(".pptile").first.click()
    page.wait_for_selector(".ppbig")
    page.evaluate("() => document.querySelectorAll('.ppacts > :not(.ppuse)').forEach((b) => b.remove())")
    page.evaluate(TEXT_SCALE, 2)
    redrawn(page)
    big, use = (page.locator(q).bounding_box() for q in (".ppbig", ".ppacts .ppuse"))
    assert big["width"] >= least and use["y"] >= big["y"] + big["height"], (big, use)
    assert use["y"] + use["height"] <= height - 20, (big, use)


@pytest.mark.parametrize(
    "width,height,least", [(1500, 1000, 128), (1700, 1080, 180), (1800, 900, 128), (1920, 970, 128)]
)
def test_a_printing_with_two_buttons_keeps_its_picture_clear_of_them(
    screen,  # noqa: F811
    server,  # noqa: F811
    width: int,
    height: int,
    least: int,
) -> None:
    page = screen("laptop")
    resize(page, {"width": width, "height": height})
    _open(page, server.base, "/decks/42")
    page.evaluate("() => { MtgPrintPick.open({name: 'Sol Ring', onPick() {}, onWatch() {}}) }")
    page.locator(".pptile").first.click()
    page.wait_for_selector(".ppacts .ppwatch")
    page.evaluate(TEXT_SCALE, 2)
    redrawn(page)
    big, acts = (page.locator(q).bounding_box() for q in (".ppbig", ".ppacts"))
    assert big["width"] >= least and acts["y"] >= big["y"] + big["height"], (big, acts)
    assert acts["y"] + acts["height"] <= height, (big, acts)


@pytest.mark.parametrize(
    "width,height",
    [
        (984, 1016),
        (1180, 820),
        (1280, 900),
        (1366, 768),
        (1500, 1000),
        (1700, 1080),
        (1760, 1080),
        (1800, 900),
        (1920, 1040),
        (1920, 1080),
    ],
)
def test_a_picked_printing_is_shown_whole_above_its_buttons(
    screen,  # noqa: F811
    server,  # noqa: F811
    width: int,
    height: int,
) -> None:
    page = screen("laptop")
    resize(page, {"width": width, "height": height})
    _open(page, server.base, "/decks/42")
    page.evaluate("() => { MtgPrintPick.open({name: 'Sol Ring', onPick() {}, onWatch() {}}) }")
    page.wait_for_selector(".ppacts .ppwatch")
    page.evaluate(TEXT_SCALE, 2)
    redrawn(page)
    page.locator(".printpick .ppbox").evaluate("(b) => b.scrollTo(0, 0)")
    page.locator(".pptile").nth(1).evaluate("(t) => t.click()")

    def clear() -> None:
        redrawn(page)
        big, acts, shut, box = (
            page.locator(f".printpick {q}").bounding_box() for q in (".ppbig", ".ppacts", ".close", ".ppbox")
        )
        assert acts["y"] >= big["y"] + big["height"] - 1, (big, acts)
        assert big["y"] >= shut["y"] + shut["height"], (big, shut)
        ends = page.evaluate(
            "() => [...document.querySelectorAll('.ppacts > *')].map((b) => b.getBoundingClientRect().bottom)"
        )
        assert max(ends) <= box["y"] + box["height"], (ends, box)

    clear()
    before = page.locator(".printpick .ppbig").bounding_box()["height"]
    page.locator(".ppacts .ppwatch").evaluate("(b) => b.click()")
    page.wait_for_selector(".ppacts .ppwatched")
    clear()
    if width in (1760, 1920):
        assert page.locator(".printpick .ppbig").bounding_box()["height"] >= before - 1


def test_a_watched_printing_follows_the_size_of_the_window(screen, server) -> None:  # noqa: F811
    page = screen("laptop")
    resize(page, {"width": 1920, "height": 1080})
    _open(page, server.base, "/decks/42")
    page.evaluate("() => { MtgPrintPick.open({name: 'Sol Ring', onPick() {}, onWatch() {}}) }")
    page.wait_for_selector(".ppacts .ppwatch")
    page.evaluate(TEXT_SCALE, 2)
    redrawn(page)
    page.locator(".pptile").nth(1).evaluate("(t) => t.click()")
    page.locator(".ppacts .ppwatch").evaluate("(b) => b.click()")
    page.wait_for_selector(".ppacts .ppwatched")
    redrawn(page)
    full = page.locator(".printpick .ppbig").bounding_box()["height"]
    for width, height in ((1700, 1080), (1700, 1040), (1280, 900), (1500, 1000), (1920, 1080)):
        resize(page, {"width": width, "height": height})
        redrawn(page)
        redrawn(page)
        big, acts = (page.locator(f".printpick {q}").bounding_box() for q in (".ppbig", ".ppacts"))
        assert acts["y"] >= big["y"] + big["height"] - 1, (width, height, big, acts)
    assert abs(big["height"] - full) <= 1, (big, full)


@pytest.mark.parametrize("width,height", [(984, 1016), (1366, 768), (1700, 1080)])
def test_a_printing_picked_on_a_phone_is_clear_when_the_window_opens_wide(
    screen,  # noqa: F811
    server,  # noqa: F811
    width: int,
    height: int,
) -> None:
    page = screen("phone")
    resize(page, {"width": 412, "height": 915})
    _open(page, server.base, "/decks/42")
    page.evaluate("() => { MtgPrintPick.open({name: 'Sol Ring', onPick() {}, onWatch() {}}) }")
    page.wait_for_selector(".pptile")
    page.evaluate(TEXT_SCALE, 2)
    redrawn(page)
    page.locator(".pptile").nth(1).evaluate("(t) => t.click()")
    redrawn(page)
    resize(page, {"width": width, "height": height})
    redrawn(page)
    redrawn(page)
    big, acts = (page.locator(f".printpick {q}").bounding_box() for q in (".ppbig", ".ppacts"))
    assert acts["y"] >= big["y"] + big["height"] - 1, (big, acts)


@pytest.mark.parametrize("picked", [False, True])
def test_a_resize_leaves_the_filters_of_the_printings_where_they_are(screen, server, picked: bool) -> None:  # noqa: F811
    page = screen("laptop")
    resize(page, {"width": 1366, "height": 768})
    _open(page, server.base, "/decks/42")
    page.evaluate("() => { MtgPrintPick.open({name: 'Sol Ring', onPick() {}, onWatch() {}}) }")
    page.wait_for_selector(".ppacts .ppwatch")
    page.evaluate(TEXT_SCALE, 2)
    redrawn(page)
    box = page.locator(".printpick .ppbox")
    if picked:
        page.locator(".pptile").nth(1).evaluate("(t) => t.click()")
        redrawn(page)
        box.evaluate("(b) => b.scrollTo(0, 40)")
    box.evaluate("(b) => b.scrollTo(0, 0)")
    for width, height in ((1362, 768), (1180, 820), (984, 1016)):
        resize(page, {"width": width, "height": height})
        redrawn(page)
        redrawn(page)
        assert box.evaluate("(b) => b.scrollTop") == 0, (width, height)


@pytest.mark.parametrize("width,height", [(360, 800), (390, 844), (412, 915)])
def test_a_watched_printing_shows_its_buttons_on_a_phone(
    screen,  # noqa: F811
    server,  # noqa: F811
    width: int,
    height: int,
) -> None:
    page = screen("phone")
    resize(page, {"width": width, "height": height})
    _open(page, server.base, "/decks/42")
    page.evaluate("() => { MtgPrintPick.open({name: 'Sol Ring', onPick() {}, onWatch() {}}) }")
    page.wait_for_selector(".pptile")
    page.evaluate(TEXT_SCALE, 2)
    redrawn(page)
    for tile in (1, 2, 2):
        page.locator(".pptile").nth(tile).evaluate("(t) => t.click()")
        redrawn(page)
        big, pane = (page.locator(f".printpick {q}").bounding_box() for q in (".ppbig", ".pppreview"))
        assert big["y"] >= pane["y"], (tile, big, pane)
        if page.locator(".ppacts .ppwatched").count():
            break
        page.locator(".ppacts .ppwatch").evaluate("(b) => b.click()")
        page.wait_for_selector(".ppacts .ppwatched")
        redrawn(page)
        box = page.locator(".printpick .ppbox").bounding_box()
        for button in page.locator(".ppacts > *").all():
            at = button.bounding_box()
            assert box["y"] <= at["y"] and at["y"] + at["height"] <= box["y"] + box["height"], (at, box)
        page.locator(".ppacts .ppback").evaluate("(b) => b.click()")


SPLIT_DATES = """(sel) => [...document.querySelectorAll(sel)].filter((t) => t.offsetWidth).flatMap((t) => {
  const text = t.firstChild, at = text.data.lastIndexOf(' ') + 1, r = document.createRange();
  const lines = (from, to) => {
    r.setStart(text, from); r.setEnd(text, to); return r.getClientRects().length; };
  return lines(0, at - 1) === 1 && lines(at, text.length) === 1 ? [] : [t.textContent]; })"""


@pytest.mark.parametrize("width", [320, 360, 600, 640, 673])
def test_a_date_of_another_year_stays_inside_a_small_deck_tile(screen, server, width: int) -> None:  # noqa: F811
    page = screen("phone")
    resize(page, {"width": width, "height": 900})
    _open(page, server.base, "/decks")
    page.evaluate(
        """() => { document.documentElement.dataset.cardSize = 's';
          for (const t of document.querySelectorAll('ul.decklist.grid time'))
            t.setAttribute('datetime', '2024-11-28T12:00:00Z');
          MtgText.refreshTimes(); }"""
    )
    for text in (1, 2):
        page.evaluate(TEXT_SCALE, text)
        redrawn(page)
        over = page.evaluate(
            """() => [...document.querySelectorAll('ul.decklist.grid time')].map((t) => {
              const r = document.createRange(); r.selectNodeContents(t);
              const lines = [...r.getClientRects()].map((q) => q.right);
              return Math.max(...lines) - t.closest('a').getBoundingClientRect().right; })"""
        )
        assert over and max(over) < 0, (text, over)
        assert page.evaluate(SPLIT_DATES, "ul.decklist.grid time") == []


@pytest.mark.parametrize("width", [320, 360])
def test_a_date_of_another_year_breaks_before_its_year_in_the_activity_list(
    screen,  # noqa: F811
    server,  # noqa: F811
    width: int,
) -> None:
    page = screen("phone")
    resize(page, {"width": width, "height": 900})
    _open(page, server.base, "/admin/activity")
    page.evaluate(
        """() => { for (const t of document.querySelectorAll('.act-table time'))
            t.setAttribute('datetime', '2024-11-28T12:00:00Z');
          MtgText.refreshTimes(); }"""
    )
    page.evaluate(TEXT_SCALE, 2)
    redrawn(page)
    assert page.locator(".act-table time").count()
    assert page.evaluate(SPLIT_DATES, ".act-table time") == []


EMPTY = "() => [...document.querySelectorAll('svg.i')].filter((s) => !s.childElementCount).length"


@pytest.mark.parametrize("path", ["/decks/42/help", "/decks/42/contest", "/decks/42/registration"])
def test_a_box_written_into_the_page_has_no_empty_picture(screen, server, path: str) -> None:  # noqa: F811
    page = screen("phone")
    _open(page, server.base, path)
    page.locator(".mtgbox .acts .primary:visible").first.wait_for()
    settled(page)
    assert page.locator(".mtgbox .acts .primary:visible svg.i > *").count() > 0
    assert page.evaluate(EMPTY) == 0


@pytest.mark.parametrize("width", [600, 673, 884, 1280])
@pytest.mark.parametrize("name", ["TheGrandmasterOfFlowers2024", "W" * 20, "X" * 45])
def test_a_follow_name_without_a_break_stays_on_the_page(screen, server, width: int, name: str) -> None:  # noqa: F811
    page = screen("laptop")
    resize(page, {"width": width, "height": 900})
    _open(page, server.base, "/decks/47")
    page.evaluate(TEXT_SCALE, 2)
    page.evaluate(
        """(name) => { const s = document.querySelector('.banner [data-social$=follow] > span');
          s.textContent = 'Follow ' + name; }""",
        name,
    )
    redrawn(page)
    row, button = page.evaluate(
        """() => ['.banner .social', '.banner [data-social$=follow]']
          .map((q) => document.querySelector(q).getBoundingClientRect().right)"""
    )
    assert button <= row + 1, (row, button)
    assert page.evaluate("() => document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("width", [834, 884, 1280])
def test_a_long_follow_button_takes_a_line_of_its_own(screen, server, width: int) -> None:  # noqa: F811
    page = screen("laptop")
    resize(page, {"width": width, "height": 1000})
    _open(page, server.base, "/decks/47")
    for name in ("Planeswalker_Archivist_of_the_Multiverse", "amy"):
        page.evaluate(
            """(name) => { const s = document.querySelector('.banner [data-social$=follow] > span');
              s.textContent = 'Follow ' + name; }""",
            name,
        )
        redrawn(page)
        got = page.evaluate(
            """() => [...document.querySelectorAll('.banner .social > .soc')].filter((b) => b.offsetHeight)
              .map((b) => { const r = b.getBoundingClientRect();
                return [r.top, r.height, r.width].map(Math.round); })"""
        )
        assert len(got) == 5 and all(h <= 48 for _, h, _ in got), (name, got)
        first = got[:4]
        assert max(w for *_, w in first) - min(w for *_, w in first) <= 1, (name, got)
        assert (got[4][0] > got[0][0]) == (len(name) > 5 and width < 1280 or got[4][2] > got[0][2] + 1), got


def test_the_approval_words_use_the_width_at_large_text(screen, server) -> None:  # noqa: F811
    page = screen("fold-cover")
    _open(page, server.base, "/admin/settings")
    look = """() => [...document.querySelectorAll('#f-approval_mode_default .mode-opt')].map((o) => {
      const box = o.getBoundingClientRect(), r = document.createRange();
      r.selectNodeContents(o.querySelector('.mode-pick > span'));
      const word = r.getBoundingClientRect(), b = o.querySelector('summary').getBoundingClientRect();
      const high = parseFloat(getComputedStyle(o.querySelector('.mode-pick')).lineHeight);
      return { lines: Math.round(word.height / high), under: b.top - word.bottom,
        right: box.right - b.right, foot: box.bottom - b.bottom }; })"""
    assert all(o["under"] < 0 for o in page.evaluate(look))
    page.evaluate(TEXT_SCALE, 2)
    redrawn(page)
    big = page.evaluate(look)
    assert len(big) == 3 and max(o["lines"] for o in big) <= 3, big
    assert all(0 <= o["under"] <= 24 and 0 <= o["right"] <= 4 and 0 <= o["foot"] <= 6 for o in big), big


@pytest.mark.parametrize("device", ["phone", "laptop"])
def test_printings_that_could_not_load_leave_no_empty_box(screen, server, device: str) -> None:  # noqa: F811
    page = screen(device)
    _open(page, server.base, "/decks/42?view=text")
    page.route(
        re.compile(r"/scan/api/prints\?"),
        lambda r: r.fulfill(status=503, content_type="application/json", body='{"ok":false,"error":"down"}'),
    )
    row = page.locator(".deckview .row[data-card='Sol Ring'][data-zone='main']").first
    row.click(button="right")
    page.locator(".ctxmenu [role=menuitem]", has_text="Printings…").click()
    page.locator(".printpick .ppstatus.error .btn").wait_for()
    settled(page)
    box, again = (page.locator(q).bounding_box() for q in (".printpick .ppbox", ".printpick .ppstatus .btn"))
    assert box["y"] + box["height"] - again["y"] - again["height"] <= 60, (box, again)
    assert "The gateway did not answer." in page.locator(".printpick .pperr").inner_text()
    page.locator(".printpick .ppstatus .btn").focus()
    with page.expect_response(re.compile(r"/scan/api/prints\?")):
        page.keyboard.press("Enter")
    page.wait_for_function("() => document.activeElement.textContent === 'Try again'")
    page.unroute(re.compile(r"/scan/api/prints\?"))
    page.keyboard.press("Enter")
    page.wait_for_function("() => document.activeElement.matches('.printpick .pptile')")


def test_every_verb_of_a_box_has_a_picture_and_it_is_the_shared_one() -> None:
    static = Path(__file__).parent.parent / "src/mtg_gateway/static"
    one = r"^    \"?([\w-]+)\"?: (\"<(?:path|rect|circle).*\"),?$"
    box = dict(re.findall(one, (static / "box.js").read_text("utf-8"), re.M))
    shared = dict(re.findall(one, (static / "cardmenu.js").read_text("utf-8"), re.M))
    verbs = re.search(r"var VERBS = \{(.*?)\};", (static / "box.js").read_text("utf-8"), re.S)[1]
    named = set(re.findall(r": \"([\w-]+)\"", verbs))
    assert len(named) >= 14 and named <= set(box) | set(shared), named - set(box)
    both = named & set(shared) & set(box)
    assert {n: box[n] for n in both} == {n: shared[n] for n in both}


def test_a_long_setting_name_stays_on_one_line_where_it_fits(screen, server) -> None:  # noqa: F811
    page = screen("laptop")
    resize(page, {"width": 673, "height": 841})
    _open(page, server.base, "/admin/settings")
    page.evaluate(TEXT_SCALE, 2)
    redrawn(page)
    name = page.locator(".set-lock code", has_text="MTG_WATCHLISTS_ENABLED").first
    assert name.evaluate("(e) => e.getClientRects()[0].height / parseFloat(getComputedStyle(e).fontSize)") < 2


@pytest.mark.parametrize("width,text,beside", [(620, 2, False), (673, 1, True), (884, 2, True)])
def test_a_long_card_name_in_the_binder_list_is_whole(
    screen,  # noqa: F811
    server,  # noqa: F811
    width: int,
    text: int,
    beside: bool,
) -> None:
    page = screen("laptop")
    resize(page, {"width": width, "height": 960})
    _open(page, server.base, "/collection?view=list")
    if text == 2:
        page.evaluate(TEXT_SCALE, 2)
        redrawn(page)
    settled(page)
    got = page.locator("ul.colllist .row .name", has_text="Asmoranomardicadaistinaculdacar").first.evaluate(
        """(e) => { const r = document.createRange(); r.selectNodeContents(e);
          const pic = e.closest('.cardc').querySelector('.thumb, img, .ph').getBoundingClientRect();
          return { lines: new Set([...r.getClientRects()].map((q) => Math.round(q.top))).size,
            beside: e.getBoundingClientRect().left >= pic.right - 1 }; }"""
    )
    assert got == {"lines": 1, "beside": beside}, got
