from __future__ import annotations

import pytest

from .test_fixall_g8_browser import BOX, _box
from .test_look_points_browser import site as site
from .test_look_points_browser import visit as visit


def test_the_table_of_modes_is_stacked_before_its_columns_get_too_narrow(visit) -> None:
    for width, stacked in ((673, True), (1280, False)):
        page = visit("/guide/ref-approval", width, touch=width < 1000)
        cells = page.locator(".guide tbody tr:first-child td").evaluate_all("cs => cs.map(c => c.offsetTop)")
        assert (len(set(cells)) == 4) is stacked, width


@pytest.mark.parametrize("text", [1, 2])
def test_no_line_stands_under_the_last_row_of_a_guide_table(visit, text: int) -> None:
    page = visit("/guide/ref-tools", 673, text)
    lines = page.locator(".gadv tbody tr").evaluate_all(
        """rs => [rs.at(-2), rs.at(-1)].map(r => [r, ...r.children].some(
        e => parseFloat(getComputedStyle(e).borderBottomWidth) > 0))"""
    )
    assert lines == [True, False]


def test_a_lone_next_button_has_its_words_in_the_middle(visit) -> None:
    page = visit("/guide/tut-start", 720)
    b = _box(page, ".gturn .btn")
    left = page.locator(".gturn .btn").evaluate(
        "b => { const r = document.createRange(); r.selectNodeContents(b);"
        " return r.getBoundingClientRect().x; }"
    )
    right = page.locator(".gturn .btn svg").evaluate(BOX)["r"]
    assert abs((left - b["x"]) - (b["r"] - right)) <= 3
    assert page.locator(".gturn .btn").count() == 1


@pytest.mark.parametrize(("width", "text", "beside"), [(1280, 2, False), (1280, 1, True), (900, 1, True)])
def test_the_list_of_topics_folds_away_where_the_letters_are_large(
    visit, width: int, text: int, beside: bool
) -> None:
    page = visit("/guide/how-approve", width, text, touch=False)
    side, main = _box(page, ".gside"), _box(page, ".gmain")
    assert (side["r"] <= main["x"]) is beside
    assert page.locator(".gnav summary").is_visible() is not beside
    assert page.locator(".gnav nav").is_visible() is beside
    if not beside:
        page.locator(".gnav summary").click()
        assert page.locator(".gnav nav a[aria-current=page]").is_visible()


def test_the_way_back_to_the_top_shows_over_long_search_results(visit) -> None:
    page = visit("/guide/search?q=deck", 412, 2)
    top = page.locator(".gtop")
    assert not top.is_visible()
    page.evaluate("window.scrollTo(0, 3000)")
    top.wait_for(state="visible")
    top.click()
    page.wait_for_function("window.scrollY < 5")


def test_every_place_of_the_word_is_marked_while_typing(visit) -> None:
    page = visit("/guide", 1280, touch=False)
    page.locator("#guide-q").fill("deck")
    page.locator("#guide-results li").first.wait_for()
    for snip in page.locator("#guide-results .snip").all():
        said = snip.inner_text().lower()
        assert snip.locator("mark").count() == said.count("deck")


def test_copy_stands_beside_every_command_that_fits_on_one_line(visit) -> None:
    page = visit("/install?for=codex", 720)
    lines = page.locator(".copyline").evaluate_all(
        """ls => ls.map(l => l.children[1].getBoundingClientRect().top
        < l.children[0].getBoundingClientRect().bottom)"""
    )
    assert len(lines) >= 2 and all(lines)
    page = visit("/install?for=codex", 360, 2)
    assert _box(page, ".copyline .btn")["y"] >= _box(page, ".copyline .copyval")["b"]


def test_a_code_word_leaves_no_room_before_its_mark(visit) -> None:
    page = visit("/install?for=claude", 1366, 2, touch=False)
    assert page.locator(".inst .glue.led code").count() and page.locator(".inst .glue.shut code").count()
    room = page.locator(".inst .glue code").evaluate_all(
        """cs => cs.map(c => { const s = getComputedStyle(c), g = c.closest('.glue');
        const f = parseFloat(s.fontSize);
        return [g.matches('.led') ? parseFloat(s.paddingLeft) / f : 0,
          g.matches('.shut') ? parseFloat(s.paddingRight) / f : 0]; })"""
    )
    assert room and max(max(r) for r in room) <= 0.12
