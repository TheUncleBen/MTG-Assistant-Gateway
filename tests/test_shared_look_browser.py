from __future__ import annotations

import io

import pytest

from .test_fix_pass_browser import _contrast
from .test_look_points_browser import site, visit
from .waits import redrawn, resize, settled, sized

pytest.importorskip("playwright")
Image = pytest.importorskip("PIL.Image")

__all__ = ["site", "visit"]

BIG_TEXT = "(t) => { document.documentElement.style.fontSize = 14 * t + 'px'; }"
TICKS = """() => [...document.querySelectorAll('input[type=checkbox], input[type=radio], .radio')]
  .filter((e) => getComputedStyle(e).opacity !== '0').map((e) => e.getBoundingClientRect())
  .filter((r) => r.width > 8).map((r) => [r.width, r.height])"""
TICKED = [
    ("/watchlist", ""),
    ("/proposals", ""),
    ("/admin/settings", ""),
    ("/account/assistants/default", ""),
    ("/collection?view=list", "Select"),
    ("/collection?view=list", "Add cards"),
    ("/decks?view=list", "Select"),
]


@pytest.mark.parametrize(("path", "press"), TICKED)
def test_every_tick_box_is_20_px_and_doubles_with_the_text(visit, path: str, press: str) -> None:
    page = visit(path, 1280, touch=False)
    if press:
        page.locator(f"main :is(button, a, summary):visible:has-text('{press}')").first.click()
        redrawn(page)
    small = page.evaluate(TICKS)
    assert small and all(size == [20, 20] for size in small), small
    page.evaluate(sized(BIG_TEXT), 2)
    redrawn(page)
    large = page.evaluate(TICKS)
    assert large and all(size == [40, 40] for size in large), large


MODES = """() => [...document.querySelectorAll('.mode-opt')].filter((o) => o.checkVisibility()).map((o) => {
  const s = o.querySelector('details.mode-info > summary'), a = o.getBoundingClientRect();
  if (!s || s.parentElement.open) return 0;
  return Math.round(s.getBoundingClientRect().bottom - a.bottom); })"""


@pytest.mark.parametrize("text", [1, 2])
@pytest.mark.parametrize("width", [360, 1280])
def test_a_modes_info_button_stays_inside_its_row(visit, width: int, text: int) -> None:
    page = visit("/account/assistants/default", width, text)
    over = page.evaluate(MODES)
    assert over and max(over) <= 0, over


def _press(page, text: str) -> None:
    page.locator(f"main :is(button, a, summary):visible:has-text('{text}')").first.click()
    redrawn(page)


FIELDS = """() => [...document.querySelectorAll(
    '.mtgbox .body :is(input:not([type=checkbox], [type=file], [type=hidden]), .msel-btn)')]
  .filter((e) => e.checkVisibility()).map((e) => {
  const s = getComputedStyle(e), r = e.getBoundingClientRect();
  const b = e.closest('.body').getBoundingClientRect();
  return [s.fontWeight, s.paddingLeft, r.left - b.left >= 3 && b.right - r.right >= 3]; })"""


@pytest.mark.parametrize("text", [1, 2])
def test_typed_fields_look_like_the_pick_lists_beside_them(visit, text: int) -> None:
    page = visit("/collection?view=list", 360, text)
    _press(page, "Add cards")
    page.locator(".mtgbox .body .msel-btn:visible").first.wait_for()
    fields = page.evaluate(FIELDS)
    assert len(fields) >= 4 and len({tuple(f) for f in fields}) == 1, fields
    assert fields[0][0] == "400" and fields[0][2], fields


def test_a_pasted_list_keeps_its_inner_room_and_even_letters(visit) -> None:
    page = visit("/collection?view=list", 1280, touch=False)
    _press(page, "Import a list")
    look = page.locator("#importtext").evaluate(
        "(e) => { const s = getComputedStyle(e); return [parseFloat(s.paddingLeft), s.fontFamily]; }"
    )
    assert look[0] >= 7 and "monospace" in look[1], look


def test_filters_stand_beside_the_field_they_belong_to(visit) -> None:
    page = visit("/cards", 1280, touch=False)
    tops = page.evaluate(
        "() => [...document.querySelectorAll('.srow .ui-search, .srow > .sp-open')]"
        ".filter((e) => e.checkVisibility()).map((e) => Math.round(e.getBoundingClientRect().top))"
    )
    assert len(tops) == 2 and tops[0] == tops[1], tops


def test_a_pick_list_is_titled_with_its_label_alone(visit) -> None:
    page = visit("/watchlist", 412)
    _press(page, "Watch a card")
    seen = []
    for button in page.locator(".mtgbox .msel-btn:visible, .w-addrow .msel-btn:visible").all():
        button.click()
        redrawn(page)
        seen.append(page.locator(".msel-list .head.title").inner_text().upper())
        page.keyboard.press("Escape")
    assert "FINISH" in seen and "LIST" in seen, seen


def test_a_long_pick_list_shows_that_it_goes_on(visit) -> None:
    page = visit("/cards", 1280, touch=False)
    resize(page, {"width": 1280, "height": 420})
    page.locator(".rbar .msel-btn:visible").last.click()
    redrawn(page)
    marks = "(e) => [e.scrollHeight > e.clientHeight + 1, e.classList.contains('more-end')]"
    rows = page.locator(".msel-list")
    assert rows.evaluate(marks) == [True, True]
    rows.evaluate("(e) => e.scrollTo(0, e.scrollHeight)")
    page.wait_for_function("() => !document.querySelector('.msel-list').classList.contains('more-end')")
    assert "more-start" in (rows.get_attribute("class") or "")


@pytest.mark.parametrize(("theme", "arrow"), [("light", "chevron-light.svg"), ("dark", "chevron.svg")])
def test_the_arrow_of_a_pick_list_has_the_color_of_the_switches(visit, theme: str, arrow: str) -> None:
    page = visit("/cards", 1280, touch=False)
    page.evaluate("(t) => { document.documentElement.dataset.theme = t; }", theme)
    look = page.locator(".rbar .msel-btn:visible").first.evaluate(
        "(e) => getComputedStyle(e).backgroundImage"
    )
    assert arrow in look, look


def test_a_suggested_row_is_high_enough_to_press(visit) -> None:
    page = visit("/watchlist", 360)
    _press(page, "Watch a card")
    page.locator(".mtgbox input[data-suggest]:visible, .w-addrow input[data-suggest]:visible").first.fill(
        "so"
    )
    page.wait_for_selector(".suggest-list li[role=option]")
    rows = page.evaluate(
        "() => [...document.querySelectorAll('.suggest-list li[role=option]')]"
        ".map((e) => e.getBoundingClientRect().height)"
    )
    assert rows and min(rows) >= 43.9, rows


@pytest.mark.parametrize("text", [1, 2])
def test_an_empty_name_is_told_at_the_field(visit, text: int) -> None:
    page = visit("/decks?view=list", 360, text)
    _press(page, "New package")
    page.locator("[form=npf][data-busy-label]").click()
    redrawn(page)
    got = page.locator(".mtgbox #np-name").evaluate(
        """(e) => { const m = e.closest('.mtgbox').querySelector('.field-err'), r = m.getBoundingClientRect();
        const b = e.getBoundingClientRect();
        return [e.getAttribute('aria-invalid'), r.top - b.bottom < 2 * r.height, r.bottom <= innerHeight,
          document.activeElement === e]; }"""
    )
    assert got == ["true", True, True, True], got


def test_the_reason_for_a_no_is_two_lines_in_the_pages_letters(visit) -> None:
    page = visit("/proposals", 360)
    page.evaluate(
        "() => window.MtgBox.open({ title: 'Reject', body: Object.assign(document.createElement('label'),"
        "{ className: 'reason', innerHTML: \"Reason<textarea rows='2'></textarea>\" }) })"
    )
    look = page.locator(".mtgbox .reason textarea").evaluate(
        "(e) => [e.getBoundingClientRect().height < 90,"
        " getComputedStyle(e).fontFamily === getComputedStyle(document.body).fontFamily]"
    )
    assert look == [True, True], look


@pytest.mark.parametrize("text", [1, 1.5, 2])
@pytest.mark.parametrize("width", [320, 360, 412, 673, 800])
def test_the_tabs_of_a_new_deck_keep_one_layout(visit, width: int, text: float) -> None:
    page = visit("/decks?view=list", width, text)
    _press(page, "New deck")
    turns = page.evaluate(
        """() => new Promise((done) => { let n = 0; const t = document.querySelector('.nd-tabs');
        const o = new MutationObserver((m) => { n += m.length; });
        o.observe(t, { attributes: true, attributeFilter: ['class'] });
        setTimeout(() => { o.disconnect(); done(n); }, 500); })"""
    )
    assert turns == 0, turns


STEPS = """() => [...document.querySelectorAll('.ui-step')].filter((s) => s.checkVisibility()).slice(0, 1)
  .flatMap((s) => [...s.querySelectorAll('button')].map((b) => {
    const c = getComputedStyle(b), r = b.getBoundingClientRect(), i = b.querySelector('svg');
    return [r.width === r.height, r.width, c.borderTopColor, c.borderTopLeftRadius, c.backgroundColor,
      i.getBoundingClientRect().width].join(' '); }))"""


@pytest.mark.parametrize("text", [1, 2])
def test_every_stepper_has_the_same_square_buttons(visit, text: int) -> None:
    looks = [
        look
        for path in ("/collection?view=list", "/collection?view=grid")
        for look in visit(path, 360, text).evaluate(STEPS)
    ]
    assert len(looks) == 4 and len(set(looks)) == 1 and looks[0].startswith("true"), looks


SQUARE = """() => [...document.querySelectorAll('.kebab, .icon-only')].filter((b) => b.checkVisibility())
  .map((b) => [b.offsetWidth, b.offsetHeight, b.className]).filter(([w, h]) => Math.abs(w - h) > 1)"""


@pytest.mark.parametrize(
    "path", ["/", "/decks?view=grid", "/proposals", "/forum/thread/700001", "/watchlist"]
)
def test_a_button_with_only_an_icon_is_square_at_large_text(visit, path: str) -> None:
    uneven = visit(path, 360, 2).evaluate(SQUARE)
    assert uneven == [], uneven


def test_the_alerts_box_ends_with_its_main_button(visit) -> None:
    page = visit("/account", 1280, touch=False)
    page.locator(".topbar .bell").click()
    page.locator(".mtgbox .acts .btn-primary").wait_for()
    words = page.evaluate(
        """() => [...document.querySelectorAll('.mtgbox .acts > :is(a, button)')].filter((e) => e.offsetWidth)
          .map((e) => [e.getBoundingClientRect(), e.textContent.trim()])
          .sort((a, b) => Math.round(a[0].top - b[0].top) || a[0].left - b[0].left).map((x) => x[1])"""
    )
    last = ["Close", "Settings", "Open all alerts"]
    assert words in (last, [last[2], *last[:2]]), words


@pytest.mark.parametrize("text", ["https://archidekt.com/decks/123456", "123456"])
def test_compare_shows_no_list_for_a_link_or_an_id(visit, text: str) -> None:
    page = visit("/decks/42/compare", 360)
    field = page.locator("#cmp-with")
    field.fill(text)
    page.wait_for_function("() => !document.querySelector('.suggest-list')?.checkVisibility()")
    redrawn(page)
    assert not page.locator(".suggest-list:visible").count()


ADD_RED_ROWS = """() => [...document.querySelectorAll('.menu')].find((m) => m.checkVisibility())
  .insertAdjacentHTML('beforeend', '<a href="#" class="danger one">Revoke</a>' +
  '<button class="danger two">Revoke</button>')"""


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_a_red_menu_row_keeps_its_contrast_when_marked(visit, theme: str) -> None:
    page = visit("/lists/btags", 1280, touch=False)
    page.evaluate("(t) => { document.documentElement.dataset.theme = t; }", theme)
    page.locator("main .rowmenu > summary:visible").first.click()
    page.evaluate(ADD_RED_ROWS)
    page.keyboard.press("Shift")
    looks = []
    for row in (".danger.one", ".danger.two"):
        for mark in ("focus", "hover"):
            getattr(page.locator(row), mark)()
            page.wait_for_function("() => !document.getAnimations().length")
            looks.append(
                page.locator(row).evaluate(
                    "(e) => { const c = getComputedStyle(e); return [c.backgroundColor, c.color]; }"
                )
            )
    assert len({tuple(look) for look in looks}) == 1, looks
    assert _contrast(*looks[0]) >= 4.5, looks[0]


@pytest.mark.parametrize("width", [360, 1280])
def test_the_fade_of_a_long_menu_reaches_its_edge(visit, width: int) -> None:
    page = visit("/collection?view=grid", width, touch=width < 600)
    resize(page, {"width": width, "height": 320})
    page.locator("main .kebab:visible").first.click()
    redrawn(page)
    menu = page.locator(".ctxmenu")
    menu.evaluate("(e) => e.scrollTo(0, (e.scrollHeight - e.clientHeight) / 2)")
    page.wait_for_function("() => document.querySelector('.ctxmenu').matches('.more-start.more-end')")
    redrawn(page)
    shot = Image.open(io.BytesIO(menu.screenshot())).convert("RGB")
    w, h = shot.size
    for y in (2, h - 3):
        row = {shot.getpixel((x, y)) for x in range(12, w - 24)}
        assert max(max(c) - min(c) for c in zip(*row, strict=True)) <= 12, (y, row)


def test_a_message_under_a_field_is_gone_when_the_box_is_opened_again(visit) -> None:
    page = visit("/decks", 360)
    opener = page.locator("[data-box-open=newpkg]").first
    show = "(e) => { const d = e.closest('details'); if (d) d.open = true; e.click(); }"
    opener.evaluate(show)
    settled(page)
    box = page.locator("#newpkg")
    box.locator(".acts button", has_text="Create package").click()
    assert box.locator(".field-err:visible").inner_text() == "Give the package a name."
    page.keyboard.press("Escape")
    page.wait_for_function("() => !document.documentElement.classList.contains('mtgbox-open')")
    opener.evaluate(show)
    settled(page)
    assert box.locator(".field-err:visible").count() == 0
    assert box.locator("[aria-invalid]").count() == 0


def test_the_picture_of_a_red_menu_row_is_red(visit) -> None:
    page = visit("/collection?view=grid", 1280, touch=False)
    page.locator("main .kebab:visible").first.click()
    redrawn(page)
    color = "(e) => getComputedStyle(e).color"
    row = page.locator(".ctxmenu .danger").first
    assert row.locator(".i").first.evaluate(color) == row.evaluate(color)


def test_a_title_does_not_shrink_to_make_room_for_a_button(visit) -> None:
    page = visit("/", 360)
    page.locator(".home .ui-head h1").evaluate(
        "(e) => { e.textContent = 'Hi Alexandria Winterbourne-Castellanos'; }"
    )
    redrawn(page)
    page.wait_for_function("() => document.querySelector('.home .ui-head').classList.contains('acts-under')")
    size = "(e) => parseFloat(getComputedStyle(e).fontSize) * (parseFloat(e.style.zoom) || 1)"
    assert page.locator(".home .ui-head h1").evaluate(size) >= 25


@pytest.mark.parametrize("width", [360, 412])
def test_a_box_title_with_one_long_word_is_never_smaller_than_the_boxs_text(visit, width: int) -> None:
    page = visit("/decks", width)
    page.evaluate(sized(BIG_TEXT), 2)
    page.evaluate(
        """() => window.MtgBox.open({ title: 'Rename landfall-and-ramp-synergies-with-an-extra-long-tag-name',
          body: Object.assign(document.createElement('p'), { textContent: 'Words' }), actions: [] })"""
    )
    settled(page)
    size = "(e) => parseFloat(getComputedStyle(e).fontSize) * (parseFloat(e.style.zoom) || 1)"
    title = page.locator(".mtgbox-scrim .mtgbox .bh h2")
    assert title.evaluate(size) >= page.locator(".mtgbox-scrim .mtgbox .body p").evaluate(size) - 0.1
    assert title.evaluate("(e) => e.scrollWidth <= e.clientWidth + 1")


UNDER = """() => {
  const x = document.querySelector('.mtgbox-scrim .mtgbox .bx').getBoundingClientRect(), out = [];
  for (let y = x.top + 2; y < x.bottom; y += 6) for (let at = 24; at < x.left; at += 12) {
    const e = document.elementFromPoint(at, y), own = e && !e.closest('.bxhold') && e.closest('h2, .body p');
    if (!own) continue;
    const r = document.createRange();
    r.selectNodeContents(own);
    for (const q of r.getClientRects())
      if (q.top < y && q.bottom > y && q.right > x.left + 2) out.push(own.textContent.slice(0, 40)); }
  return out; }"""


@pytest.mark.parametrize("by", [20, 60, 200])
def test_words_go_away_under_a_strip_beside_the_close_button(visit, by: int) -> None:
    page = visit("/decks", 360)
    page.evaluate(
        """() => { const d = document.createElement('div');
          for (let i = 0; i < 60; i++) { const p = document.createElement('p');
            p.textContent = 'A line of words that fills the box from side to side, number ' + i;
            d.append(p); }
          window.MtgBox.open({ body: d, title: "A title of more lines on a phone",
            actions: [window.MtgBox.button('Close', 'btn'),
              window.MtgBox.button('Save it', 'primary')] }); }"""
    )
    settled(page)
    box = page.locator(".mtgbox-scrim .mtgbox")
    box.evaluate("(e, y) => { e.classList.add('flow'); e.scrollTo({ top: y, behavior: 'instant' }); }", by)
    redrawn(page)
    under = page.evaluate(UNDER)
    assert under == []
