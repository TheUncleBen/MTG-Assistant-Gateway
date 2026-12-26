from __future__ import annotations

import re
from collections.abc import Iterator

import pytest

from .input_room import INPUT_ROOM
from .test_deck_extras_browser import _open_from_deck_menu, _seed
from .test_printing_picker_browser import PNG, Server, _chromium
from .test_scan_browser import _chromium_path
from .waits import expect, open_page, redrawn, sized

pytest.importorskip("playwright")

BOX = """e => { const r = e.getBoundingClientRect();
  return {x: r.left, y: r.top, w: r.width, h: r.height, r: r.right, b: r.bottom}; }"""

OWN_WIDTH = """e => { const c = e.cloneNode(true);
  c.style.cssText = 'position:absolute;width:max-content;max-width:none;flex:none;min-width:0';
  e.parentElement.appendChild(c);
  const w = c.getBoundingClientRect().width; c.remove(); return w; }"""

HINT = (
    """e => { const s = getComputedStyle(e);
  const pen = document.createElement('canvas').getContext('2d');
  pen.font = s.fontWeight + ' ' + s.fontSize + ' ' + s.fontFamily;
  return {hint: pen.measureText(e.placeholder).width, pad: parseFloat(s.paddingLeft),
          room: """
    + INPUT_ROOM
    + """(e),
          rem: parseFloat(getComputedStyle(document.documentElement).fontSize)}; }"""
)

ROW_GAP = 8
LONG = " Set this picture as the cover of the whole deck from now on"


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
def site(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Server, str]]:
    server = Server(tmp_path_factory.mktemp("boxes"), writes=True)
    _seed(server.ark)
    server.start()
    try:
        yield server, server.sign_in_and_link()
    finally:
        server.stop()


@pytest.fixture
def visit(site, chromium) -> Iterator[object]:
    server, sid = site
    opened = []

    def go(path: str, width: int, text: int = 14):
        kw = {"has_touch": True, "is_mobile": True} if width < 600 else {}
        ctx = chromium.new_context(viewport={"width": width, "height": 900}, service_workers="block", **kw)
        opened.append(ctx)
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        ctx.route(
            re.compile(r"https://cards\.scryfall\.io/.*"),
            lambda route: route.fulfill(status=200, content_type="image/png", body=PNG),
        )
        page = ctx.new_page()
        open_page(page, server.base + path)
        if text != 14:
            page.evaluate(
                sized("t => document.documentElement.style.setProperty('font-size', t + 'px', 'important')"),
                text,
            )
            page.evaluate("() => window.dispatchEvent(new Event('resize'))")
            redrawn(page)
        return page

    yield go
    for ctx in opened:
        ctx.close()


def box(found) -> dict:
    return found.evaluate(BOX)


def relabel(button, words: str) -> None:
    button.evaluate("(b, words) => { b.lastChild.textContent = words; }", words)


def test_a_settings_button_longer_than_its_row_wraps_its_words_inside_it(visit) -> None:
    page = visit("/decks/42/settings", 600, 28)
    button = page.locator("#cover .ds-inline > button.btn")
    one_line = box(button)["h"]
    relabel(button, LONG)
    row, grown = box(page.locator("#cover .ds-inline")), box(button)
    assert grown["r"] <= row["r"] + 1 and grown["x"] >= row["x"] - 1, (row, grown)
    assert grown["h"] > one_line * 1.3, (one_line, grown)


def test_a_settings_button_that_wraps_under_its_box_fills_the_line(visit) -> None:
    page = visit("/decks/42/settings", 600, 28)
    for card in ("#tags", "#collaborators"):
        row = box(page.locator(f"{card} .ds-inline"))
        field = box(page.locator(f"{card} .ds-inline > :first-child"))
        button = box(page.locator(f"{card} .ds-inline > button"))
        assert button["y"] >= field["b"], (card, field, button)
        assert abs(button["w"] - row["w"]) <= 1, (card, row, button)
    wide = visit("/decks/42/settings", 1280)
    row = box(wide.locator("#tags .ds-inline"))
    button = box(wide.locator("#tags .ds-inline > button"))
    assert button["w"] < row["w"] / 3, (row, button)


@pytest.mark.parametrize("card", ["#cover", "#folder"])
def test_a_themed_chooser_takes_the_rows_room_and_its_button_stays_as_wide_as_its_words(
    visit, card: str
) -> None:
    page = visit("/decks/42/settings", 1280)
    row = box(page.locator(f"{card} .ds-inline"))
    chooser = box(page.locator(f"{card} .ds-inline > button.msel-btn"))
    button = page.locator(f"{card} .ds-inline > button.btn")
    taken = box(button)
    assert abs(taken["w"] - button.evaluate(OWN_WIDTH)) <= 2, (taken, button.evaluate(OWN_WIDTH))
    assert abs(chooser["w"] + ROW_GAP + taken["w"] - row["w"]) <= 2, (row, chooser, taken)


def test_box_hints_stay_whole_in_a_wide_font_at_320_px_and_200_percent_text(visit) -> None:
    page = visit("/decks/42/settings", 320, 28)
    fields = page.locator(".ds .ds-inline input, .ds form.catnew .row input[type=text]")
    expect(fields).to_have_count(3)
    for i in range(3):
        fields.nth(i).evaluate("e => { e.style.fontFamily = 'DejaVu Sans'; }")
        seen = fields.nth(i).evaluate(HINT)
        assert seen["hint"] <= seen["room"], (i, seen)
    usual = visit("/decks/42/settings", 390)
    for i in range(3):
        seen = usual.locator(".ds .ds-inline input, .ds form.catnew .row input[type=text]").nth(i)
        assert seen.evaluate(HINT)["pad"] == 14, seen.evaluate(HINT)


def test_a_narrow_cover_card_puts_the_picker_under_the_picture(visit) -> None:
    narrow = visit("/decks/42/settings", 820, 28)
    picture, field = box(narrow.locator(".ds-cover .pv")), box(narrow.locator(".ds-cover .field"))
    assert field["y"] >= picture["b"], (picture, field)
    wide = visit("/decks/42/settings", 1280)
    picture, field = box(wide.locator(".ds-cover .pv")), box(wide.locator(".ds-cover .field"))
    assert field["x"] >= picture["r"], (picture, field)


def test_a_settings_action_longer_than_a_phone_card_wraps_inside_it(visit) -> None:
    page = visit("/decks/42/settings", 320, 28)
    button = page.locator(".ds .acts [data-box-open='tplbox']")
    relabel(button, LONG)
    card, grown = box(button.locator("xpath=..")), box(button)
    assert grown["r"] <= card["r"] + 1 and grown["x"] >= card["x"] - 1, (card, grown)
    assert button.evaluate("b => b.scrollWidth <= b.clientWidth + 1")
    assert page.evaluate("() => document.documentElement.scrollWidth") <= 320


TICKS = """pop => [...pop.querySelectorAll('label')].map(l => {
  const tick = l.querySelector('input').getBoundingClientRect();
  const word = l.querySelector('span').getBoundingClientRect();
  return {w: tick.width, h: tick.height, beside: word.left >= tick.right && word.top < tick.bottom
          && word.bottom > tick.top}; })"""


@pytest.mark.parametrize("where", ["new-package-box", "settings-row"])
def test_format_tick_boxes_stay_small_beside_their_words_where_inputs_are_full_width(
    visit, where: str
) -> None:
    if where == "new-package-box":
        page = visit("/decks", 1280)
        page.locator("[data-box-open='newpkg']").click()
        root = page.locator("#newpkg")
    else:
        page = visit("/decks/50/settings", 1280)
        root = page.locator("#package")
    root.locator(".fmts-pick > summary").click()
    ticks = root.locator(".pickm-pop.fmts")
    expect(ticks).to_be_visible()
    seen = ticks.evaluate(TICKS)
    assert seen and all(t["w"] == 18 and t["h"] == 18 and t["beside"] for t in seen), seen


def test_only_a_list_of_switches_has_rules_between_them_never_a_lone_switch(visit) -> None:
    rule = "e => parseFloat(getComputedStyle(e).borderTopWidth)"
    decks = visit("/decks", 1280)
    decks.locator("[data-box-open='newpkg']").click()
    lone = decks.locator("#newpkg .dx-switch")
    expect(lone).to_be_visible()
    assert lone.evaluate(rule) == 0
    page = visit("/decks/42", 1280)
    listed = _open_from_deck_menu(page, "Add a package…", "package").locator(".dx-switches > .dx-switch")
    expect(listed).to_have_count(3)
    assert [listed.nth(i).evaluate(rule) for i in range(3)] == [0, 1, 1]


def test_the_source_chips_stand_further_from_the_filters_than_the_filters_from_each_other(visit) -> None:
    page = visit("/decks/42", 390)
    opened = _open_from_deck_menu(page, "Add a package…", "package")
    chips = box(opened.locator(".dx-mine .ui-chips"))
    fields = opened.locator(".dx-pkf .field")
    first, second = box(fields.nth(0)), box(fields.nth(1))
    between_fields = second["y"] - first["b"]
    assert between_fields > 0
    assert first["y"] - chips["b"] > between_fields + 1, (chips, first, second)


def test_the_package_filters_stack_when_large_text_leaves_the_box_too_narrow_for_three(visit) -> None:
    page = visit("/decks/42", 900, 28)
    fields = _open_from_deck_menu(page, "Add a package…", "package").locator(".dx-pkf .field")
    seen = [box(fields.nth(i)) for i in range(3)]
    assert seen[1]["y"] >= seen[0]["b"] and seen[2]["y"] >= seen[1]["b"], seen
    wide = visit("/decks/42", 1280)
    fields = _open_from_deck_menu(wide, "Add a package…", "package").locator(".dx-pkf .field")
    seen = [box(fields.nth(i)) for i in range(3)]
    assert len({round(s["y"]) for s in seen}) == 1, seen


def test_compare_on_a_phone_leaves_no_empty_band_under_the_other_deck_box(visit) -> None:
    page = visit("/decks/42/compare", 390)
    field = box(page.locator(".cmp-form .row .fld input"))
    button = box(page.locator(".cmp-form .row button"))
    assert 0 <= button["y"] - field["b"] <= 14, (field, button)
