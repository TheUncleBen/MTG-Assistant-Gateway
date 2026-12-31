from __future__ import annotations

from collections.abc import Iterator

import pytest

from .input_room import INPUT_ROOM
from .test_kept_collection_2_browser import BOX, FRAMES, _context, box, chromium
from .test_printing_picker_browser import Server
from .waits import open_page, sized

pytest.importorskip("playwright")

__all__ = ["chromium"]


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory, chromium) -> Iterator[tuple[Server, str]]:
    server = Server(tmp_path_factory.mktemp("decks"))
    server.start()
    try:
        sid = server.sign_in_and_link()
        yield server, sid
    finally:
        server.stop()


@pytest.fixture
def visit(site, chromium) -> Iterator[object]:
    server, sid = site
    opened = []

    def go(path: str, width: int, *, text: int = 100, box_of: str = "", scripts: bool = True):
        ctx = _context(chromium, server, sid, width, scripts)
        opened.append(ctx)
        page = ctx.new_page()
        open_page(page, server.base + path)
        if text != 100:
            page.evaluate(
                sized("t => document.documentElement.style.setProperty('font-size', t + '%', 'important')"),
                text,
            )
        if box_of:
            page.locator(f"[data-box-open={box_of}]:visible").first.click()
            page.locator(".mtgbox-scrim.in .mtgbox").wait_for()
        if scripts:
            page.evaluate("() => window.dispatchEvent(new Event('resize'))")
            page.evaluate(FRAMES)
            page.evaluate(FRAMES)
        return page

    yield go
    for ctx in opened:
        ctx.close()


def new_deck(visit, width: int, *, text: int = 100):
    return visit("/decks", width, text=text, box_of="newdeck")


NEW = ".mtgbox-scrim.in .nd-box "
SETTINGS = "/decks/42/settings"


def test_the_two_switches_of_new_deck_are_one_group_and_their_rows_touch(visit) -> None:
    page = new_deck(visit, 1280)
    switches = page.locator(NEW + ".nd-fields > .switch")
    first, second = switches.nth(0).evaluate(BOX), switches.nth(1).evaluate(BOX)
    assert second["y"] == pytest.approx(first["b"], abs=1), (first, second)


def test_at_very_large_text_the_words_of_new_decks_three_tabs_wrap_inside_the_sheet(visit) -> None:
    page = new_deck(visit, 320, text=400)
    assert page.locator(NEW + ".nd-tabs [role=tab]").count() == 3
    over = page.locator(NEW + ".nd-tabs [role=tab]").evaluate_all(
        "tabs => { const sheet = tabs[0].closest('.mtgbox').getBoundingClientRect();"
        " return tabs.filter(t => { const r = t.getBoundingClientRect(), s = t.querySelector('span');"
        "   return r.right > sheet.right + 1 || s.scrollWidth > s.clientWidth + 1"
        "     || s.getBoundingClientRect().right > r.right + 1; }).map(t => t.textContent.trim()); }"
    )
    assert over == []


@pytest.mark.parametrize("text", [100, 200])
def test_the_new_deck_preview_keeps_its_picture_and_its_letter_clear_of_the_count(visit, text: int) -> None:
    page = new_deck(visit, 1600, text=text)
    page.wait_for_function("() => document.getAnimations().every(a => a.playState !== 'running')")
    picture, letter = box(page, NEW + ".ndtile .thumb"), box(page, NEW + ".ndtile .ini")
    assert picture["h"] == 110 and (picture["w"] == 240 if text == 100 else picture["w"] > 240)
    ink = page.locator(NEW + ".ndtile .ini").evaluate(
        "(e) => { const g = document.createRange(); g.selectNodeContents(e); "
        "const r = g.getBoundingClientRect(); return [r.top, r.bottom]; }"
    )
    size = page.locator(NEW + ".ndtile .ini").evaluate("(e) => parseFloat(getComputedStyle(e).fontSize)")
    top = (ink[0] + ink[1]) / 2 - size * 0.37
    count = box(page, NEW + ".ndtile .views")
    assert top >= count["b"] - 1 or count["r"] <= picture["x"] + picture["w"] / 2 - size * 0.4, (count, top)
    assert letter["b"] <= picture["b"] and top + size * 0.74 <= picture["b"], (picture, top, size)


def test_at_double_text_on_a_laptop_the_preview_stays(visit) -> None:
    assert new_deck(visit, 1440).locator(NEW + ".nd-prev").is_visible()
    large = new_deck(visit, 1440, text=200)
    assert large.locator(NEW + ".nd-prev").is_visible()


def test_at_large_text_deck_name_stacks_over_format_and_keeps_its_room(visit) -> None:
    normal = new_deck(visit, 700)
    name, beside = box(normal, NEW + ".nd-top > :nth-child(1)"), box(normal, NEW + ".nd-top > :nth-child(2)")
    assert beside["x"] >= name["r"], (name, beside)
    large = new_deck(visit, 700, text=200)
    name, under = box(large, NEW + ".nd-top > :nth-child(1)"), box(large, NEW + ".nd-top > :nth-child(2)")
    assert under["y"] >= name["b"], (name, under)


HINTS = (
    """inputs => inputs.map(i => { const s = getComputedStyle(i);
  const ink = document.createElement('canvas').getContext('2d');
  ink.font = s.fontStyle + ' ' + s.fontWeight + ' ' + s.fontSize + ' ' + s.fontFamily;
  return {hint: i.placeholder, needs: ink.measureText(i.placeholder).width,
    has: """
    + INPUT_ROOM
    + """(i)}; })"""
)


def test_on_a_320px_phone_at_double_text_the_new_packages_hints_show_whole(visit) -> None:
    page = visit("/decks", 320, text=200, box_of="newpkg")
    seen = page.locator(".mtgbox-scrim.in .np-box input[type=text][placeholder]:visible").evaluate_all(HINTS)
    assert len(seen) >= 2 and [s for s in seen if s["needs"] > s["has"] + 1] == [], seen


def test_new_decks_cards_switch_keeps_its_icons_on_a_phone(visit) -> None:
    page = new_deck(visit, 390)
    tabs = page.locator(NEW + ".nd-tabs [role=tab]")
    assert tabs.count() == 3
    for i in range(3):
        assert tabs.nth(i).locator("svg.i").is_visible(), i


def test_on_a_computer_deck_settings_stay_in_the_middle_with_the_section_list_beside(visit) -> None:
    page = visit(SETTINGS, 1600)
    column, nav = box(page, ".ds"), box(page, ".ds-nav")
    middle = page.evaluate("() => document.documentElement.clientWidth / 2")
    assert nav["r"] <= column["x"], (nav, column)
    assert column["x"] + column["w"] / 2 == pytest.approx(middle, abs=2), (column, middle)


def test_a_settings_panel_narrow_in_its_own_text_stacks_its_cover_rows(visit) -> None:
    wide = visit(SETTINGS, 1280)
    preview, form = box(wide, ".ds-cover .pv"), box(wide, ".ds-cover .field")
    assert form["x"] >= preview["r"], (preview, form)
    narrow = visit(SETTINGS, 1130, text=200)
    preview, form = box(narrow, ".ds-cover .pv"), box(narrow, ".ds-cover .field")
    assert form["y"] >= preview["b"], (preview, form)


@pytest.mark.parametrize("width", [390, 1280])
def test_a_box_with_its_button_sits_under_its_label_at_the_rows_width(visit, width: int) -> None:
    page = visit(SETTINGS, width)
    rows = page.locator(".ds .ui-row:has(.ds-inline):visible")
    assert rows.count()
    for i in range(rows.count()):
        seen = rows.nth(i).evaluate(
            "r => { const b = e => e.getBoundingClientRect(), s = getComputedStyle(r);"
            " const lab = b(r.querySelector('.lab')), ctl = b(r.querySelector('.ctl'));"
            " return {lab: lab.bottom, ctl: ctl.top, width: ctl.width, row: b(r).width"
            "   - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight)}; }"
        )
        assert seen["ctl"] >= seen["lab"] - 1, seen
        assert seen["width"] == pytest.approx(seen["row"], abs=1), seen


def test_add_template_keeps_to_the_end_of_the_save_buttons_row(visit) -> None:
    page = visit(SETTINGS, 1280, scripts=False)
    assert page.locator("#catform .acts > .ds-save").is_visible()
    acts = box(page, "#catform .acts")
    saves, add = box(page, "#catform .acts > .ds-save"), box(page, "#catform .acts > a.btn")
    assert abs(saves["y"] - add["y"]) < 6 and add["r"] == pytest.approx(acts["r"], abs=1), (saves, add)
    assert add["w"] < acts["w"] / 3, (acts, add)


def test_cancel_comes_before_save_changes_which_sits_at_the_rows_right_end(visit) -> None:
    page = visit(SETTINGS, 1280, scripts=False)
    row = ".ds form.settings .acts.ds-save"
    assert page.locator(row + " > .btn-primary").is_visible()
    whole, save = box(page, row), box(page, row + " > .btn-primary")
    cancel = page.locator(row).get_by_text("Cancel").evaluate(BOX)
    assert 0 < cancel["w"] and cancel["r"] <= save["x"], (cancel, save)
    assert save["r"] == pytest.approx(whole["r"], abs=1), (save, whole)


@pytest.mark.parametrize("width", [390, 1280])
def test_every_category_name_box_lines_up_also_on_a_row_without_delete(visit, width: int) -> None:
    page = visit(SETTINGS, width)
    rows = page.locator("ul.ds-cats > li[data-cat]").evaluate_all(
        "els => els.map(li => ({del: !!li.querySelector('.del'),"
        " right: li.querySelector('.nm input').getBoundingClientRect().right}))"
    )
    assert {r["del"] for r in rows} == {True, False}, rows
    assert max(r["right"] for r in rows) - min(r["right"] for r in rows) < 1, rows


def test_the_create_category_button_fills_its_line_when_it_wraps_under_the_field(visit) -> None:
    page = visit(SETTINGS, 390)
    row, field = box(page, "#catnew .row"), box(page, "#catnew .row input[type=text]")
    button = box(page, "#catnew .row .btn")
    assert button["y"] >= field["b"], (field, button)
    assert button["w"] == pytest.approx(row["w"], abs=1), (row, button)


def test_beside_a_settings_box_its_button_keeps_its_own_width_and_the_box_takes_the_rest(visit) -> None:
    page = visit(SETTINGS, 1280)
    lines = page.locator(".ds .ds-inline:visible").evaluate_all(
        "els => els.map(line => { const button = [...line.children].filter(c =>"
        "   c.matches('button:not(.msel-btn), .btn:not(.msel-btn)') && c.getClientRects().length).pop();"
        " if (!button) return null;"
        " const was = button.getBoundingClientRect(); button.style.flex = '0 0 auto';"
        " const own = button.getBoundingClientRect().width; button.style.flex = '';"
        " return {wide: was.width, own, right: line.getBoundingClientRect().right - was.right}; })"
        ".filter(Boolean)"
    )
    assert lines
    for line in lines:
        assert line["wide"] <= line["own"] + 8 and line["right"] <= 1, lines
