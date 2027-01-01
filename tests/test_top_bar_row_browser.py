from __future__ import annotations

import pytest

from . import ui_matrix as M
from .input_room import INPUT_ROOM
from .test_overflow_sweep_browser import _seed, server  # noqa: F401
from .test_scan_browser import _chromium_path
from .waits import open_page, redrawn, resize, sized

pytest.importorskip("playwright")

SCREENS = {d.key: d for d in M.DISPLAYS}

BAR = (
    r"""() => {
  const bar = document.querySelector('.topbar');
  const shown = (e) => e && e.getClientRects().length > 0 && getComputedStyle(e).visibility !== 'hidden';
  const parts = [...bar.querySelectorAll('.brand, nav.site > *, .topsearch .box, nav.user > *')].filter(shown)
    .map((e) => e.getBoundingClientRect()).sort((a, b) => a.left - b.left);
  const input = bar.querySelector('.topsearch input');
  const room = """
    + INPUT_ROOM
    + """;
  const pen = document.createElement('canvas').getContext('2d');
  pen.font = getComputedStyle(input).font;
  return {
    high: bar.getBoundingClientRect().height,
    rows: parts.some((p, i) => i && (p.top >= parts[i - 1].bottom || p.bottom <= parts[i - 1].top)) ? 2 : 1,
    gap: Math.min(...parts.slice(1).map((p, i) => p.left - parts[i].right)),
    field: shown(input),
    room: shown(input) ? room(input) : 0,
    hint: pen.measureText('Cards and decks').width,
    asked: input.placeholder,
    whole: room(input) >= pen.measureText(input.placeholder).width,
    button: shown(bar.querySelector('.searchbtn')),
    name: (() => {
      const word = bar.querySelector('.brand .word');
      const box = bar.querySelector('.brand').getBoundingClientRect();
      return shown(word) && word.getBoundingClientRect().bottom <= box.bottom + 1;
    })(),
    inBar: shown(bar.querySelector('a.bell')),
    wide: document.documentElement.scrollWidth - innerWidth,
  };
}"""
)


@pytest.fixture
def screen(server):  # noqa: F811
    from playwright.sync_api import sync_playwright

    sid, _ = _seed(server)
    exe = _chromium_path()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])

        def make(key: str):
            ctx = browser.new_context(**SCREENS[key].context())
            ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
            return ctx.new_page()

        yield make
        browser.close()


def _bar(page, base: str, text: int) -> dict:
    open_page(page, base + "/history")
    if text > 1:
        page.evaluate(M.TEXT_SCALE, text)
    redrawn(page)
    return page.evaluate(BAR)


@pytest.mark.parametrize("text", [1, 2])
@pytest.mark.parametrize("key", ["fold-673", "laptop"])
def test_the_top_bar_is_one_row_with_room_between_its_parts_at_every_width(screen, server, key, text):  # noqa: F811
    page = screen(key)
    bad = []
    open_page(page, server.base + "/history")
    for width in range(320, 1001, 10):
        resize(page, {"width": width, "height": 800})
        page.evaluate(sized("(px) => { document.documentElement.style.fontSize = px + 'px' }"), 14 * text)
        redrawn(page)
        got = page.evaluate(BAR)
        fits = got["high"] <= 72 and got["rows"] == 1 and got["gap"] >= 7.95 and got["wide"] <= 0
        if not (fits and (got["field"] or got["button"])):
            bad.append((width, got))
    assert not bad, "\n".join(map(str, bad[:10]))


@pytest.mark.parametrize("text", [1, 2])
@pytest.mark.parametrize("key", [k for k, d in SCREENS.items() if d.width >= 600])
def test_the_search_field_shows_its_whole_hint_and_a_computer_keeps_the_bell(screen, server, key, text):  # noqa: F811
    got = _bar(screen(key), server.base, text)
    assert got["field"] and got["whole"], got
    beside = text == 2 and got["name"] and key in ("fold-800", "fold-884", "tablet", "between")
    assert got["asked"] == ("Search" if beside else "Cards and decks"), got
    assert got["name"] or key == "between" or text == 2 and key not in ("fold-open", "laptop", "desktop"), got
    assert got["inBar"] or not key.startswith(("laptop", "desktop")), got


@pytest.mark.parametrize("key", ["fold-600", "tablet", "fold-884", "laptop"])
def test_the_suggestions_of_the_top_search_are_whole_in_view(screen, server, key):  # noqa: F811
    page = screen(key)
    _bar(page, server.base, 2)
    page.locator(".topbar .topsearch input").fill("sol")
    page.wait_for_selector(".topbar .suggest-list li")
    box = page.locator(".topbar .suggest-list").bounding_box()
    left = page.evaluate("() => document.querySelector('.topbar .wrap').getBoundingClientRect().left")
    assert box["x"] >= left and box["x"] + box["width"] <= page.viewport_size["width"], (box, left)


@pytest.mark.parametrize("text", [1, 2])
@pytest.mark.parametrize("key", ["fold-600", "tablet", "fold-open", "laptop"])
def test_a_long_server_name_never_pushes_the_bar_past_the_window(screen, server, key, text):  # noqa: F811
    page = screen(key)
    _bar(page, server.base, text)
    for name in ("The Friday Night Magic Library of Our Town", "W" * 40):
        page.evaluate("(n) => { document.querySelector('.topbar .brand .word').textContent = n }", name)
        redrawn(page)
        got = page.evaluate(BAR)
        assert got["wide"] <= 0 and got["rows"] == 1 and got["gap"] >= 7.95, (name, got)
        assert got["whole"] and got["asked"] in ("Cards and decks", "Search"), (name, got)


@pytest.mark.parametrize(
    ("css", "sees"),
    [
        (".topbar .topsearch{margin-right:-4px!important}", lambda got: got["gap"] < 7.95),
        (
            ".topbar .wrap{flex-wrap:wrap!important} .topbar .right{flex:0 0 100%!important}",
            lambda got: got["rows"] == 2,
        ),
        (
            ".topbar .topsearch{min-width:0!important;max-width:7rem!important}",
            lambda got: got["room"] < got["hint"],
        ),
        (
            ".topbar .topsearch input{padding-right:28rem!important}",
            lambda got: got["room"] < got["hint"],
        ),
        (".topbar a.bell{display:none!important}", lambda got: not got["inBar"]),
    ],
    ids=["gap", "rows", "hint", "padding", "bell"],
)
def test_the_bar_check_sees_a_planted_fault(screen, server, css, sees):  # noqa: F811
    page = screen("laptop")
    assert not sees(_bar(page, server.base, 2))
    page.add_style_tag(content=css)
    redrawn(page)
    assert sees(page.evaluate(BAR))


def test_the_bar_never_widens_a_600_px_touch_page_at_the_largest_text(screen, server):  # noqa: F811
    page = screen("tablet")
    resize(page, {"width": 600, "height": 900})
    open_page(page, server.base + "/history")
    page.evaluate(sized("document.documentElement.style.fontSize = '32px'"))
    redrawn(page)
    redrawn(page)
    assert page.evaluate("document.documentElement.scrollWidth") == 600


def test_the_bar_keeps_its_gaps_on_wide_windows(screen, server):  # noqa: F811
    page = screen("laptop")
    open_page(page, server.base + "/history")
    bad = []
    for text in (14, 28):
        page.evaluate(sized("(px) => { document.documentElement.style.fontSize = px + 'px' }"), text)
        for width in range(1000, 1941, 40):
            resize(page, {"width": width, "height": 800})
            redrawn(page)
            seen = page.evaluate(BAR)
            if seen["rows"] > 1 or seen["gap"] < 7.9:
                bad.append((text, width, seen["rows"], round(seen["gap"], 1)))
    assert bad == []


@pytest.mark.parametrize("px", [28, 32])
def test_a_tablet_browser_has_one_bar_row_and_the_name_where_it_fits_at_large_text(screen, server, px):  # noqa: F811
    page = screen("tablet")
    resize(page, {"width": 984, "height": 800})
    open_page(page, server.base + "/history")
    page.evaluate(sized("(px) => { document.documentElement.style.fontSize = px + 'px' }"), px)
    bars = {}
    for width in (900, 984, 1100, 1190, 1279):
        resize(page, {"width": width, "height": 800})
        redrawn(page)
        bars[width] = page.evaluate(BAR)
    assert [w for w, b in bars.items() if w >= 984 and not b["name"]] == [], bars
    assert [
        w for w, b in bars.items() if b["rows"] > 1 or b["high"] > px * 3 or b["gap"] < 7.5 or b["wide"] > 0
    ] == []


@pytest.mark.parametrize("key", ["tablet", "app"])
def test_the_server_name_takes_the_place_of_the_long_search_hint(screen, server, key):  # noqa: F811
    page = screen(key)
    resize(page, {"width": 834, "height": 800})
    open_page(page, server.base + "/history")
    plain = page.evaluate(BAR)
    assert plain["asked"] == "Cards and decks" and plain["name"]
    page.evaluate(sized("() => { document.documentElement.style.fontSize = '28px' }"))
    redrawn(page)
    seen = {}
    for width in (600, 720, 780, 834, 884, 984):
        resize(page, {"width": width, "height": 800})
        redrawn(page)
        b = seen[width] = page.evaluate(BAR)
        assert b["rows"] == 1 and b["whole"] and b["gap"] >= 7.5 and b["wide"] <= 0, (width, b)
    assert [w for w, b in seen.items() if b["name"]] == [834, 884, 984]
    assert [w for w, b in seen.items() if b["asked"] == "Search"] == [834, 884]
    resize(page, {"width": 834, "height": 800})
    page.evaluate(
        "(t) => { document.querySelector('.brand .word').textContent = t }", "A longer name of a server " * 2
    )
    redrawn(page)
    long = page.evaluate(BAR)
    assert not long["name"] and long["asked"] == "Cards and decks", long
    resize(page, {"width": 1100, "height": 800})
    page.evaluate("() => { document.querySelector('.brand .word').textContent = 'W'.repeat(40) }")
    page.evaluate("() => window.dispatchEvent(new Event('resize'))")
    redrawn(page)
    wide = page.evaluate(BAR)
    assert not wide["name"] and wide["room"] > 500, wide


@pytest.mark.parametrize(
    "ua,width,name", [("app", 600, ""), ("app", 673, ""), ("app", 984, "W" * 40), ("", 834, "")]
)
@pytest.mark.parametrize("big", [28, 32])
def test_the_server_name_comes_back_with_the_smaller_text(screen, server, ua, width, name, big):  # noqa: F811
    page = screen("fold-673")
    resize(page, {"width": width, "height": 800})
    open_page(page, server.base + "/history")
    if ua:
        page.evaluate("() => document.body.classList.add('app')")
    if name:
        page.evaluate("(n) => { document.querySelector('.topbar .brand .word').textContent = n; }", name)
    names = []
    for px in (14, big, 14):
        page.evaluate(sized("(px) => { document.documentElement.style.fontSize = px + 'px' }"), px)
        redrawn(page)
        redrawn(page)
        names.append(page.evaluate(BAR)["name"])
    assert names[2] == names[0], names


def test_a_laptop_keeps_the_server_name_at_the_largest_text(screen, server):  # noqa: F811
    page = screen("laptop")
    open_page(page, server.base + "/history")
    page.evaluate(sized("() => { document.documentElement.style.fontSize = '32px' }"))
    redrawn(page)
    redrawn(page)
    got = page.evaluate(BAR)
    assert got["name"] and got["whole"] and got["rows"] == 1 and got["wide"] <= 0, got


LOGO_BOX = "() => document.querySelector('.topbar .brand').getBoundingClientRect().width"
SHOP = "Kitchen Table Magic"
LONG = "The Grand Kitchen Table Magic Gathering Gateway"


@pytest.mark.parametrize(
    ("key", "widths", "shows"),
    [
        ("tablet", (600, 660, 700, 740, 780, 834, 1100), {SHOP: (14, 600), LONG: (14, 800)}),
        ("laptop", (900, 920, 1000, 1060, 1100, 1200, 1279), {SHOP: (14, 1200), LONG: (0, 0)}),
    ],
)
def test_a_server_name_that_gives_way_leaves_no_empty_place(screen, server, key, widths, shows):  # noqa: F811
    page = screen(key)
    bad = []
    states = [(name, w, px) for name in (SHOP, LONG) for px in (14, 28) for w in (*widths, *widths[::-1])]
    open_page(page, server.base + "/history")
    for name, width, px in states:
        page.evaluate("(n) => { document.querySelector('.topbar .brand .word').textContent = n }", name)
        resize(page, {"width": width, "height": 800})
        page.evaluate(sized("(px) => { document.documentElement.style.fontSize = px + 'px' }"), px)
        redrawn(page)
        got = page.evaluate(BAR)
        most, least = shows[name]
        due = px <= most and width >= least
        fine = got["whole"] and got["rows"] == 1 and got["gap"] >= 7.95 and got["wide"] <= 0
        if (
            not fine
            or (due and not got["name"])
            or (not got["name"] and page.evaluate(LOGO_BOX) > 5 * px + 10)
        ):
            bad.append(
                (name, width, px, got["name"], round(page.evaluate(LOGO_BOX)), got["asked"], got["gap"])
            )
    assert not bad, "\n".join(map(str, bad))
