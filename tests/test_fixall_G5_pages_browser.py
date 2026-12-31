from __future__ import annotations

import os

import pytest

from . import test_look_points_browser as look
from .test_lists_page import WHO, _seed
from .ui_matrix import open_page
from .waits import expect, page_ready, redrawn, settled

pytest.importorskip("playwright")

site, visit = look.site, look.visit


@pytest.fixture(autouse=True)
def lists(site) -> None:
    _seed(site[0].ark)


LONG = "Interaction, removal and other answers for a very long game"
IN_VIEW = """(e) => { const r = e.getBoundingClientRect(), b = e.closest('.mtgbox').getBoundingClientRect();
  const x = r.left + r.width / 2, y = r.top + r.height / 2, at = document.elementFromPoint(x, y);
  return r.height > 0 && r.top >= Math.max(0, b.top) - 1 && r.bottom <= Math.min(innerHeight, b.bottom) + 1
    && !!at && (e.contains(at) || at.contains(e)); }"""
LINES = """(e) => { const g = document.createRange(); g.selectNodeContents(e);
  return new Set([...g.getClientRects()].filter((r) => r.width > 1).map((r) => Math.round(r.top))).size; }"""


def _shot(page, name: str) -> None:
    if where := os.environ.get("MTG_SHOTS"):
        page.screenshot(path=f"{where}/{name}.png")


def test_save_works_after_a_box_said_what_is_missing(visit) -> None:
    page = visit("/lists/defaults", 1280, touch=False)
    page.locator(".lp .ui-table .tr[data-row] .kebab").first.click()
    page.locator(".ctxmenu [role=menuitem]", has_text="Change categories").click()
    box = page.locator("#def-box")
    expect(box).to_be_visible()
    for tick in box.locator("input[name=cat]:checked").all():
        tick.evaluate("(t) => t.click()")
    save = box.locator(".acts button[type=submit]").last
    save.click()
    said = box.locator(".boxnote")
    expect(said).to_contain_text("Tick at least one category")
    assert said.evaluate(IN_VIEW)
    expect(save).to_be_enabled()
    box.locator("input[name=cat]").first.evaluate("(t) => t.click()")
    with page.expect_navigation(timeout=8000):
        save.click()
    page_ready(page)
    assert "ok=" in page.url, page.url


@pytest.mark.parametrize(("width", "text"), [(320, 1), (360, 1), (360, 2), (600, 2), (1280, 1)])
def test_a_long_template_name_stays_in_its_chip(site, visit, width: int, text: float) -> None:
    account = site[0].ark.account
    card = next(iter(account.defaults[WHO]))
    kept = account.defaults[WHO][card]
    account.defaults[WHO][card] = [LONG, "Ramp"]
    try:
        page = visit("/lists/defaults", width, text, touch=width < 900)
        chips = page.locator(".lp-chip:visible", has_text="Interaction")
        expect(chips.first).to_be_visible()
        _shot(page, f"chip-{width}-{text}")
        for over in chips.evaluate_all("(cs) => cs.map((c) => c.scrollWidth - c.clientWidth)"):
            assert over <= 1
        assert page.evaluate("() => document.documentElement.scrollWidth <= innerWidth + 1")
    finally:
        account.defaults[WHO][card] = kept


@pytest.mark.parametrize(("width", "text"), [(360, 1), (360, 2), (1280, 1)])
def test_a_refused_custom_card_says_why_where_it_is_seen(site, visit, width: int, text: float) -> None:
    page = visit("/lists/custom?new=1", width, text, touch=width < 900)
    box = page.locator("#cc-box")
    expect(box).to_be_visible()
    box.locator("#f-n").fill("Test card")
    box.locator("#f-t").fill("Creature")
    real = site[0].app.state.gateway.settings.writes_enabled
    object.__setattr__(site[0].app.state.gateway.settings, "writes_enabled", False)
    try:
        with page.expect_navigation(timeout=8000):
            box.locator(".acts button[type=submit]").last.click()
        page_ready(page)
    finally:
        object.__setattr__(site[0].app.state.gateway.settings, "writes_enabled", real)
    settled(page)
    said = page.locator("#cc-box .notice.error:visible")
    expect(said).to_have_count(1)
    _shot(page, f"refused-{width}-{text}")
    assert said.evaluate(IN_VIEW)
    expect(page.locator("#f-n")).to_have_value("Test card")


def test_a_missing_deck_or_count_is_said_at_its_field(visit) -> None:
    page = visit("/lists/custom", 360)
    page.locator(".lp .ui-table .tr[data-row] .kebab").first.click()
    page.locator(".ctxmenu [role=menuitem]", has_text="Add to deck").click()
    box = page.locator("#cc-add")
    expect(box).to_be_visible()
    expect(box.locator("select[name=deck]")).to_be_enabled()
    count = box.locator("input[name=quantity]")
    count.fill("0")
    box.locator(".acts button[type=submit]").last.click()
    expect(count).to_have_attribute("aria-invalid", "true")
    line = box.locator(".field-err:visible")
    expect(line).to_have_text("Copies must be a whole number from 1 to 99.")
    assert line.evaluate("(e, f) => e.parentNode === f.parentNode", count.element_handle())
    expect(box.locator(".boxnote:visible")).to_have_count(0)
    expect(box.locator(".acts button[type=submit]").last).to_be_enabled()
    box.locator("select[name=deck]").evaluate("(s) => { s.selectedIndex = -1; }")
    count.fill("1")
    box.locator(".acts button[type=submit]").last.click()
    expect(line).to_have_text("Pick a deck first.")
    _shot(page, "pick-a-deck")


@pytest.mark.parametrize("text", [1, 1.5, 2])
@pytest.mark.parametrize("width", [360, 884, 1280])
def test_no_picture_yet_stands_on_one_line(visit, width: int, text: float) -> None:
    page = visit("/lists/custom?new=1", width, text, touch=width < 900)
    crop = page.locator("#cc-box .lp-crop:visible")
    expect(crop).to_have_text("No picture yet")
    assert crop.evaluate(LINES) == 1


@pytest.mark.parametrize(("width", "both"), [(1280, True), (820, False), (360, False)])
@pytest.mark.parametrize("path", ["/binder?show=all", "/binder?show=want"])
def test_the_binder_keeps_its_title_while_both_panes_show(visit, path: str, width: int, both: bool) -> None:
    page = visit("/binder", width, touch=width < 900)
    first = page.locator(".bn-main").bounding_box() if both else None
    open_page(page, page.url.split("/binder")[0] + path)
    redrawn(page)
    _shot(page, f"binder-{width}-{path[-4:]}")
    h1 = page.locator("h1:visible")
    expect(h1).to_have_count(1)
    title = page.locator(".bn-main h2:visible, .bn-top h1:visible").all_inner_texts()
    if both:
        assert h1.inner_text() == "Binder" and len(title) == 2 and title[1] != "Binder"
        now = page.locator(".bn-main").bounding_box()
        assert abs(now["y"] - first["y"]) <= 1 and abs(now["x"] - first["x"]) <= 1
    else:
        assert h1.inner_text() != "Binder" and len(title) == 1


@pytest.mark.parametrize(("width", "text"), [(673, 2), (834, 2), (360, 1), (360, 2)])
def test_a_condition_stays_together_in_the_grid(visit, width: int, text: float) -> None:
    page = visit("/collection?view=grid", width, text)
    page.locator("ul.collgrid .meta .ty").first.wait_for()
    _shot(page, f"grid-{width}-{text}")
    torn = page.evaluate(
        """() => { const out = [];
          for (const ty of document.querySelectorAll('ul.collgrid .meta .ty')) {
            const w = document.createTreeWalker(ty, NodeFilter.SHOW_TEXT); let t;
            while ((t = w.nextNode())) for (const m of t.nodeValue.matchAll(/[A-Z][a-z]+ [A-Z][a-z]+/g)) {
              const g = document.createRange(); g.setStart(t, m.index); g.setEnd(t, m.index + m[0].length);
              const rs = [...g.getClientRects()].filter((r) => r.width > 1);
              const whole = rs.reduce((n, r) => n + r.width, 0);
              const lines = new Set(rs.map((r) => Math.round(r.top))).size;
              if (lines > 1 && whole + 8 < ty.clientWidth) out.push(m[0]);
            } }
          return out; }"""
    )
    assert torn == []


@pytest.mark.parametrize(("width", "text"), [(1280, 1), (360, 2)])
def test_the_dot_after_private_stands_on_the_line_of_its_word(visit, width: int, text: float) -> None:
    page = visit("/collection", width, text, touch=width < 900)
    got = page.locator(".col-vis .t b").evaluate(
        """(b) => { const at = (to) => { const i = document.createElement('i');
            i.style.cssText = 'display:inline-block;width:0;height:0'; to.append(i);
            const y = i.getBoundingClientRect().bottom; i.remove(); return y; };
          return [at(b), at(b.parentElement), at(b.parentElement.nextElementSibling)]; }"""
    )
    assert abs(got[0] - got[1]) <= 0.2, got
    assert width < 900 or abs(got[1] - got[2]) <= 0.2, got
