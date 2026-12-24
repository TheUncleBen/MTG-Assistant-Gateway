from __future__ import annotations

from collections.abc import Iterator

import pytest

from .kept_browser import borrowed, one_browser  # noqa: F401
from .test_admin_pages import MODEL, seed
from .test_cardsearch_browser import _chromium, _page
from .test_large_text_folds_browser import BROKEN
from .test_settings_page_browser import _admin
from .test_suggest_browser import Server
from .test_text_zoom_browser import ROOT_200
from .waits import open_page, redrawn

pytest.importorskip("playwright")

GLANCE = "() => document.querySelectorAll('.glance-tgl').forEach(c => { c.checked = true; })"

LONG_MEMBER = "Maximiliana Thistlewood Ravensworthington"

SPILLED = """() => [...document.querySelectorAll('.act-table .tr > *')]
  .filter(c => c.getClientRects().length)
  .filter(c => c.getBoundingClientRect().right >
    c.closest('.act-table').getBoundingClientRect().right + 1)
  .map(c => c.className + ' ' + Math.round(c.getBoundingClientRect().right))"""

WHEN = """() => [...document.querySelectorAll('.act-table .tr.ev .c-when')].map(w => {
  const r = document.createRange(); r.selectNodeContents(w);
  return [w.getBoundingClientRect().width, r.getBoundingClientRect().width];
})"""

ONE_LINE = """() => {
  const label = document.querySelectorAll('.act-page .wdg .lab')[1];
  label.textContent = 'Unterschiedlichkeiten';
  const r = document.createRange(); r.selectNodeContents(label);
  return new Set([...r.getClientRects()].map(q => Math.round(q.top))).size;
}"""

SPARKS = """() => [...document.querySelectorAll('.adm .spark')].map(s => [
  Math.round(s.closest('.wdg').getBoundingClientRect().top),
  Math.round(s.getBoundingClientRect().bottom),
  Math.round(s.closest('.wdg').querySelector('.det').getBoundingClientRect().top)])"""


@pytest.fixture(scope="module")
def server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Server]:
    s = Server(tmp_path_factory.mktemp("vc00b"), admin_group="mtg-admins")
    s.start()
    try:
        _admin(s)
        seed(s)
        s.db.upsert_user(
            "user-4",
            email="max@example.test",
            name=None,
            preferred_username=LONG_MEMBER,
            groups=["mtg-users"],
        )
        for name in ("Ponder", "Cultivate", "Swamp", "Shock", "Duress"):
            s.db.put_card_model(name.lower(), name, MODEL, "user-4", 300)
        for event in ("card_added", "collection_added"):
            s.db.audit(event, sub="user-1", detail={"count": 3})
        yield s
    finally:
        s.stop()


@pytest.fixture(scope="module")
def admin(server: Server) -> Iterator:

    exe = _chromium()
    sid = _admin(server)
    with borrowed() as p:
        browser, page, errors = _page(p, server, sid, 1280, "light", exe)

        def show(path: str, width: int, *, large: bool = False):
            page.set_viewport_size({"width": width, "height": 860})
            open_page(page, f"{server.base}{path}")
            if large:
                page.evaluate(ROOT_200)
            page.evaluate(GLANCE)
            redrawn(page)
            return page

        yield show
        browser.close()
    assert errors == []


def test_a_widgets_label_never_breaks_inside_a_word(admin) -> None:
    page = admin("/activity", 390)
    assert page.evaluate(ONE_LINE) == 1


@pytest.mark.parametrize("path", ["/admin/activity", "/activity"])
@pytest.mark.parametrize("width", [900, 1024, 1280])
def test_large_text_folds_the_activity_rows_instead_of_spilling_past_the_table(
    admin, path: str, width: int
) -> None:
    page = admin(path, width, large=True)
    assert page.locator(".act-table .tr.ev").count() >= 2
    assert page.evaluate(SPILLED) == []


def test_an_events_time_takes_only_the_room_its_words_need_on_a_phone(admin) -> None:
    times = admin("/admin/activity", 360).evaluate(WHEN)
    assert times
    assert all(box <= words + 1 for box, words in times), times


def test_an_admin_cards_heading_has_the_section_headings_space_under_it(admin) -> None:
    page = admin("/admin", 1280)
    section = page.evaluate(
        "() => { const h = document.createElement('h2'); h.textContent = 'x';"
        " const main = document.querySelector('main'); main.append(h, document.createElement('p'));"
        " return getComputedStyle(h).marginBottom; }"
    )
    cards = page.locator(".adm .ui-card > h2").evaluate_all(
        "all => all.map(h => getComputedStyle(h).marginBottom)"
    )
    assert cards and set(cards) == {section}, (cards, section)


@pytest.mark.parametrize(
    "width,large,parted", [(320, True, True), (1280, False, False)], ids=["200-percent-phone", "wide"]
)
def test_a_widgets_unit_goes_under_its_number_only_when_they_do_not_fit(
    admin, width: int, large: bool, parted: bool
) -> None:
    page = admin("/admin", width, large=large)
    big = page.locator(".adm .wdg .big", has_text="running")
    number = big.evaluate(
        "b => { const r = document.createRange(); r.selectNodeContents(b.firstChild);"
        " return r.getBoundingClientRect().toJSON(); }"
    )
    unit = big.locator("small").bounding_box()
    tile = big.bounding_box()
    assert (unit["y"] >= number["y"] + number["height"] * 0.6) is parted, (number, unit)
    assert unit["x"] + unit["width"] <= tile["x"] + tile["width"] + 1, (unit, tile)


@pytest.mark.parametrize("width", [1000, 1100])
def test_a_rows_sparklines_share_a_baseline_when_their_buttons_are_alike(admin, width: int) -> None:
    sparks = admin("/admin/metrics", width).evaluate(SPARKS)
    assert len(sparks) == 4 and len({top for top, _, _ in sparks}) == 1, sparks
    assert len({bottom for _, bottom, _ in sparks}) == 1, sparks


@pytest.mark.parametrize("width,large", [(390, False), (390, True), (1100, False)])
def test_a_spaced_member_name_wraps_inside_its_widget_button(admin, width: int, large: bool) -> None:
    page = admin("/admin/models", width, large=large)
    button = page.locator(".adm .wdg .go a", has_text=LONG_MEMBER)
    box = button.bounding_box()
    tile = page.locator(".adm .wdg", has=page.locator("a", has_text=LONG_MEMBER)).bounding_box()
    assert box["x"] + box["width"] <= tile["x"] + tile["width"], (box, tile)
    assert button.evaluate("b => b.scrollWidth <= b.clientWidth + 1")
    assert page.evaluate("document.documentElement.scrollWidth") <= width


@pytest.mark.parametrize(
    "width,large,most",
    [(1100, True, 2), (1280, False, 3)],
    ids=["under-45em-two-a-row", "wide-three-a-row"],
)
def test_overview_tiles_go_two_a_row_when_three_would_be_cramped(
    admin, width: int, large: bool, most: int
) -> None:
    page = admin("/admin", width, large=large)
    tops = [round(t.bounding_box()["y"]) for t in page.locator(".ao .ui-widgets > .wdg").all()]
    assert len(tops) == 6
    assert max(tops.count(t) for t in tops) == most, tops


@pytest.mark.parametrize("width", [900, 1100, 1280])
def test_large_text_never_splits_a_word_of_a_system_value_that_fits_its_control(admin, width: int) -> None:
    page = admin("/admin", width, large=True)
    assert page.locator(".ao .ui-row .ctl", has_text="Not configured").count()
    assert page.evaluate(BROKEN, [".ao .ui-row .ctl", ".ctl"]) == []


@pytest.mark.parametrize(
    "large,stacked", [(True, True), (False, False)], ids=["card-under-27em", "card-over-27em"]
)
def test_a_card_narrow_in_its_own_text_puts_the_label_over_the_value(
    admin, large: bool, stacked: bool
) -> None:
    page = admin("/admin", 1280, large=large)
    rows = page.locator(".ao #system .ui-row").all()
    assert rows
    for row in rows:
        label = row.locator(".lab").bounding_box()
        value = row.locator(".ctl").bounding_box()
        assert (value["y"] >= label["y"] + label["height"]) is stacked, (label, value)


def test_at_600px_and_large_text_a_metric_name_gets_the_rows_width(admin) -> None:
    page = admin("/admin/metrics", 600, large=True)
    rows = page.locator(".am .ui-table .tr.mrow").all()
    assert rows
    for row in rows:
        title = row.locator(".title").bounding_box()
        assert title["width"] >= 0.8 * row.bounding_box()["width"], title
