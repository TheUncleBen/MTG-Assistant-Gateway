from __future__ import annotations

import re

import pytest

from mtg_gateway import deck_bulk, lists_page, ui
from mtg_gateway.companion_decks import new_deck_box_html
from mtg_gateway.deck_extras import NEW_PACKAGE_INTRO
from mtg_gateway.decklist import DecklistError, parse_decklist
from mtg_gateway.theme import icon

from .test_overflow_sweep_browser import server
from .test_round8_g9_look_browser import BOX, show
from .waits import open_page, settled

pytest.importorskip("playwright")

__all__ = ["server", "show"]

DEK = (
    '<?xml version="1.0" encoding="utf-8"?>\n<Deck xmlns:xsd="http://www.w3.org/2001/XMLSchema">\n'
    '  <Cards CatID="1" Quantity="4" Sideboard="false" Name="Opt" Annotation="0" />\n</Deck>\n'
)


@pytest.mark.parametrize("text", [DEK, "\ufeff" + DEK, DEK.split("\n", 1)[1]])
def test_an_mtgo_file_is_named_as_one_that_cannot_be_read(text: str) -> None:
    with pytest.raises(DecklistError, match=r"MTGO \.dek file can't be read here"):
        parse_decklist(text)
    assert [c.name for c in parse_decklist("1 Deck of Many Things")] == ["Deck of Many Things"]


def test_the_hint_on_watching_shows_only_where_a_card_is(show) -> None:
    page = show("/cards", "phone")
    assert page.locator("#cs-hint").is_hidden()
    open_page(page, show.base + "/cards?q=s")
    assert page.locator("#cs-hint").is_visible()


@pytest.mark.parametrize("display", ["phone", "laptop"])
def test_the_strip_on_who_sees_the_binder_has_room_above_and_below_its_button(show, display: str) -> None:
    page = show("/collection", display)
    strip = page.locator(".col-vis").evaluate(BOX)
    button = page.locator(".col-vis > .btn").evaluate(BOX)
    assert min(button[1] - strip[1], strip[3] - button[3]) >= 7.5, (strip, button)


@pytest.mark.parametrize(
    ("display", "text", "beside"),
    [
        ("fold-600", 1, False),
        ("tablet", 1, True),
        ("tablet", 2, True),
        ("laptop", 1, True),
        ("laptop", 2, True),
    ],
)
def test_the_binders_name_and_tag_share_a_row_where_both_have_room(
    show, display: str, text: int, beside: bool
) -> None:
    page = show("/collection", display, text)
    name = page.locator(".spanel .search").evaluate(BOX)
    tag = page.locator(".tagg .msel-btn").evaluate(BOX)
    bar = page.locator(".spanel .rbar").evaluate(BOX)
    assert (abs(name[3] - tag[3]) <= 1 and name[2] < tag[0]) is beside, (name, tag)
    assert abs(bar[0] - name[0]) <= 1 and abs(bar[2] - tag[2]) <= 1 and bar[1] >= tag[3], (bar, tag)
    if beside:
        assert name[2] - name[0] > tag[2] - tag[0], (name, tag)


def test_the_new_package_box_says_who_can_use_a_package() -> None:
    assert NEW_PACKAGE_INTRO.startswith(
        "A package is a short list of cards that go into a deck in one step. "
        "Others can use it when it is public."
    )


@pytest.mark.parametrize("text", [1, 2])
@pytest.mark.parametrize("display", ["phone", "tablet", "laptop"])
def test_decks_and_folders_of_the_list_view_share_their_inset_and_name_size(
    show, display: str, text: int
) -> None:
    page = show("/decks?view=list", display, text)
    got = page.evaluate(
        "() => { const q = s => document.querySelector(s), x = (a, b) => q(a).getBoundingClientRect().left"
        " - q(b).getBoundingClientRect().left, f = s => parseFloat(getComputedStyle(q(s)).fontSize);"
        " return [x('.folderlist .ic', '.folderlist .folder a'), x('.decklist .thumb', '.decklist .deck a'),"
        " f('.folderlist .name'), f('.decklist .info .name')]; }"
    )
    assert abs(got[0] - got[1]) <= 1 and got[1] >= 12 and abs(got[2] - got[3]) <= 0.1, got


def test_a_member_without_public_decks_is_told_so_under_the_name(show) -> None:
    line = ".profile .who .ui-sub"
    assert show("/users/amy", "laptop").locator(line).inner_text() == "No public decks on Archidekt"
    assert show("/users/alice", "laptop").locator(line).inner_text() == "Public decks on Archidekt"


def test_two_things_shown_are_both() -> None:
    assert ui.all_shown(2, "set") == "Both sets shown."
    assert ui.all_shown(3, "set") == "All 3 sets shown."
    assert ui.all_shown(2, "") == "All 2 shown."


@pytest.mark.parametrize("display", ["phone", "fold-600", "laptop"])
def test_home_keeps_the_room_of_a_section_above_its_first_heading(show, display: str) -> None:
    page = show("/", display)
    gaps = page.evaluate(
        "() => { const top = e => { const g = document.createRange(); g.selectNodeContents(e);"
        " return g.getBoundingClientRect().top; };"
        " return top(document.querySelector('main h2'))"
        " - document.querySelector('.ui-head .acts').getBoundingClientRect().bottom; }"
    )
    assert gaps >= 25, gaps


@pytest.mark.parametrize(
    ("path", "words"), [("/search", "Search cards instead"), ("/cards", "Search decks instead")]
)
def test_a_phones_filters_end_with_the_way_to_the_other_search(show, path: str, words: str) -> None:
    page = show(path, "phone")
    assert page.locator("a.xlink:visible, .sp-xlink-sm a:visible").count() == 0
    page.locator(".sp-open").click()
    settled(page)
    link = page.locator("a.xlink:visible, .sp-xlink-sm a:visible")
    assert link.count() == 1 and link.inner_text().strip() == words
    wide = show(path, "laptop")
    assert wide.locator("a.xlink:visible").count() == 1 and wide.locator(".sp-xlink-sm:visible").count() == 0


@pytest.mark.parametrize(("display", "words"), [("phone", "press and hold it"), ("laptop", "right-click it")])
def test_the_watch_a_card_box_names_only_the_way_of_this_screen(show, display: str, words: str) -> None:
    page = show("/watchlist", display)
    page.locator("[data-box-open=w-add]:visible").first.click()
    said = page.locator("#w-add .ui-hint", has_text="You can also watch").first.inner_text()
    assert f"from Card search: {words}." in " ".join(said.replace("\xa0", " ").split()), said


def test_each_picture_of_the_lists_and_of_the_new_deck_box_has_its_own_meaning() -> None:
    icons = lists_page.TAB_ICONS
    assert icons["templates"] == "layers" and icons["tags"] == icons["btags"] == "tag"
    html = new_deck_box_html("t")
    assert f"{icon('page')}<span>Empty</span>" in html
    assert f"{icon('upload')}<span>From a file</span>" in html


def test_many_decks_move_in_the_same_folder_tree_as_one(show) -> None:
    page = show("/decks", "laptop")
    many = page.locator("#decks-bulk-move .tree label .nm").all_text_contents()
    page.locator("ul.decklist .kebab").first.click()
    page.get_by_role("menuitem", name=re.compile("Move to")).click()
    page.locator(".mtgbox .tree label:visible").first.wait_for()
    one = page.locator(".mtgbox .tree label:visible .nm").all_inner_texts()
    assert many == one and many[0] == "No folder" and len(many) > 1
    radios = page.locator("#decks-bulk-move input[name=folder_id]")
    assert radios.evaluate_all("(e, f) => e.every(x => x.getAttribute('form') === f)", deck_bulk.BULK_FORM)
    assert radios.evaluate_all("e => e.map(x => x.checked)") == [True] + [False] * (len(many) - 1)


def test_the_lower_way_to_the_scan_steps_has_its_own_name(show) -> None:
    page = show("/scan", "phone")
    page.locator("#how-it-works").wait_for()
    assert page.locator("#how-it-works").inner_text() == "More about scanning"


def test_the_two_mana_values_under_each_other_stand_without_a_word_between(show) -> None:
    apart = """() => { const r = document.querySelector('.fg.mv .range'), a = r.querySelectorAll('input');
      const under = a[1].getBoundingClientRect().top >= a[0].getBoundingClientRect().bottom;
      return [under, r.querySelector('span').getClientRects().length, a[1].placeholder]; }"""
    seen = set()
    for display, text in (("phone", 1), ("phone", 2), ("laptop", 1)):
        page = show("/cards?q=s", display, text)
        if not page.locator("#cs-more-filters").is_visible():
            page.locator(".spanel .fbtn").click()
        page.locator(".fg.mv .range").wait_for()
        settled(page)
        under, drawn, second = page.evaluate(apart)
        assert bool(drawn) is not under and second == "To", (display, text, under, drawn)
        seen.add(under)
    assert seen == {True, False}


def test_the_sort_field_of_a_search_without_results_is_no_wider_than_a_filter(show) -> None:
    page = show("/search", "laptop")
    page.evaluate("() => document.querySelectorAll('details').forEach(d => { d.open = true; })")
    settled(page)
    wide = page.locator(".spanel .rbar .g.sort").bounding_box()["width"]
    assert 0 < wide < page.locator(".spanel").first.bounding_box()["width"] * 0.4
