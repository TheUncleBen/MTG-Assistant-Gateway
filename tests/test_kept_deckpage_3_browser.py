from __future__ import annotations

import copy
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import pytest

from .input_room import INPUT_ROOM
from .test_kept_binder_hub_browser import chromium, serving
from .test_printing_picker_browser import PNG, Server
from .waits import expect, frame, open_page, settled

pytest.importorskip("playwright")

__all__ = ["chromium"]

LONG_WORD = "Asmoranomardicadaistinaculdacar"
LONG_CATEGORY = "Enchantments and other permanents that keep drawing extra cards"
TWO_WORDS = "Sea of Sorrows"
MANY_WORDS = "Aesi, Tyrant of Gyre Strait and Keeper of the Deep Places"
LONG_COST = "{2}{W}{U}{B}{R}{G}"
MIDDLE_WORD = "Wyrmbreathhousekeeper"
RULES = "\n".join(f"Line {i}: draw a card, then discard a card." for i in range(1, 13))


def _cards(deck: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {c["card"]["oracleCard"]["name"]: c for c in deck["cards"]}


def _rework(deck: dict[str, Any]) -> None:
    by_name = _cards(deck)
    for c in deck["cards"]:
        c["card"] = copy.deepcopy(c["card"])
    for name, category in (
        ("Sol Ring", LONG_CATEGORY),
        ("Simic Signet", LONG_CATEGORY),
        ("Swiftfoot Boots", LONG_WORD),
        ("Seer's Sundial", LONG_WORD),
    ):
        if by_name[name]["categories"] != ["Maybeboard"]:
            by_name[name]["categories"] = [category]
            if not any(k["name"] == category for k in deck["categories"]):
                deck["categories"].append({"name": category, "isPremier": False, "includedInDeck": True})

    def rename(old: str, new: str, **more: Any) -> None:
        card = by_name[old]["card"]["oracleCard"]
        card["name"] = new
        card.update(more)

    rename("Acidic Slime", f"{LONG_WORD} Ooze", manaCost=LONG_COST)
    rename("Avenger of Zendikar", MANY_WORDS)
    rename("Eternal Witness", TWO_WORDS, manaCost=LONG_COST)
    rename("Beast Within", MIDDLE_WORD, manaCost="{2}{G}")
    rename("Mulldrifter", "Mulldrifter", text=RULES)
    by_name["Island"]["card"]["uid"] = "00000000-0000-4000-8000-00000000a1a1"
    for name in ("Acidic Slime", "Avenger of Zendikar", "Coiling Oracle", "Arcane Denial", "Beast Within"):
        by_name[name]["label"] = "Keep,#c81e28"


def build(tmp: Any, *, rework: bool = True) -> Server:
    s = Server(tmp)
    if rework:
        _rework(s.ark.decks[42])
    return s


def opener(chromium: Any, s: Server, sid: str) -> Callable[..., Any]:
    @contextmanager
    def at(
        query: str,
        width: int,
        *,
        zoom: int = 100,
        height: int = 900,
        touch: bool = False,
        reduced: bool = False,
        theme: str = "light",
        size: str = "",
        before: str = "",
        scripts: bool = True,
    ):
        kw: dict[str, Any] = {"has_touch": True, "is_mobile": True} if touch else {}
        ctx = chromium.new_context(
            viewport={"width": width, "height": height},
            reduced_motion="reduce" if reduced else "no-preference",
            service_workers="block",
            java_script_enabled=scripts,
            **kw,
        )
        ctx.add_cookies(
            [
                {"name": "mtg_session", "value": sid, "url": s.base},
                {"name": "mtg_theme", "value": theme, "url": s.base},
            ]
        )
        ctx.route(
            "https://cards.scryfall.io/**",
            lambda r: r.fulfill(content_type="image/png", body=PNG),
        )
        if size:
            ctx.add_init_script(f"localStorage.setItem('mtg.cardsize', '{size}')")
        if before:
            ctx.add_init_script(before)
        if zoom != 100:
            ctx.add_init_script(
                "addEventListener('DOMContentLoaded', () => "
                f"document.documentElement.style.setProperty('font-size', '{zoom * 0.14}px', 'important'))"
            )
        page = ctx.new_page()
        try:
            open_page(page, f"{s.base}/decks/42{query}")
            if scripts:
                settled(page)
                frame(page)
                frame(page)
            yield page
        finally:
            ctx.close()

    return at


@pytest.fixture(scope="module")
def at(chromium: Any, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Callable[..., Any]]:
    s = build(tmp_path_factory.mktemp("vd03"))
    with serving(s):
        yield opener(chromium, s, s.sign_in_and_link())


BOX = """e => { const r = e.getBoundingClientRect();
  return {x: r.left, y: r.top, w: r.width, h: r.height, r: r.right, b: r.bottom}; }"""

ROOM = (
    """e => { const s = getComputedStyle(e), c = document.createElement('canvas').getContext('2d');
  c.font = `${s.fontStyle} ${s.fontWeight} ${s.fontSize} ${s.fontFamily}`;
  return """
    + INPUT_ROOM
    + """(e)
    - c.measureText(e.placeholder).width; }"""
)


def box(locator: Any) -> dict[str, float]:
    return locator.first.evaluate(BOX)


def test_at_large_text_on_an_open_fold_each_select_takes_a_row_so_its_words_fit(
    at: Callable[..., Any],
) -> None:
    with at("?view=stacks", 1000, zoom=200) as page:
        buttons = page.locator(".toolbar .views > .field:not(.filter) .msel-btn")
        expect(buttons).to_have_count(3)
        expect(buttons.filter(has_text="Categories")).to_have_count(1)
        tops = [round(box(buttons.nth(i))["y"]) for i in range(3)]
        cut = buttons.locator(".msel-txt").evaluate_all(
            "es => es.map(e => [e.textContent, e.scrollWidth - e.clientWidth])"
        )
        assert len(set(tops)) == 3, tops
        assert all(over <= 0 for _, over in cut), cut


@pytest.mark.parametrize("width", [700, 884])
def test_the_card_size_buttons_share_one_width_with_their_padding_and_the_filter_keeps_its_words(
    at: Callable[..., Any], width: int
) -> None:
    with at("?view=stacks", width, zoom=200) as page:
        sizes = page.locator(".toolbar .views .cardsize .sizeseg button")
        expect(sizes).to_have_count(3)
        padding = sizes.first.evaluate("e => parseFloat(getComputedStyle(e).paddingLeft)")
        widths = [box(sizes.nth(i))["w"] for i in range(3)]
        find = page.locator(".toolbar #q")
        assert min(widths) >= 44 and max(widths) - min(widths) <= 1 and padding >= 8, (widths, padding)
        assert abs(box(sizes)["y"] - box(find)["y"]) < box(find)["h"]
        assert find.evaluate(ROOM) >= 0


def test_the_view_and_more_buttons_are_for_phones_and_wider_screens_keep_the_form(
    at: Callable[..., Any],
) -> None:
    with at("?view=stacks", 390) as phone:
        expect(phone.locator(".toolbar .viewbtn")).to_be_visible()
        expect(phone.locator(".toolbar .toolmore")).to_be_visible()
        expect(phone.locator(".toolbar form.views")).to_be_hidden()
    with at("?view=stacks", 1280) as wide:
        expect(wide.locator(".toolbar .viewbtn")).to_have_count(1)
        expect(wide.locator(".toolbar .toolmore")).to_have_count(1)
        expect(wide.locator(".toolbar .viewbtn")).to_be_hidden()
        expect(wide.locator(".toolbar .toolmore")).to_be_hidden()
        expect(wide.locator(".toolbar form.views")).to_be_visible()


def test_outside_the_phone_layout_the_view_group_adds_no_box_to_the_toolbar(at: Callable[..., Any]) -> None:
    boxes = "() => document.querySelector('.toolbar .vgrp').getClientRects().length"
    with at("?view=stacks", 390) as phone:
        assert phone.evaluate(boxes) == 1
    with at("?view=stacks", 1280) as wide:
        assert wide.evaluate(boxes) == 0


def test_the_quick_add_label_is_out_of_sight_on_a_phone_but_still_read_aloud(at: Callable[..., Any]) -> None:
    with at("?view=stacks", 390) as page:
        label = page.locator("label[for=quick]")
        assert box(label)["w"] <= 1 and box(label)["h"] <= 1
        assert "- text: Add to the deck" in page.locator(".toolbar").aria_snapshot()


def test_the_category_chip_pushes_the_quick_add_box_under_it_so_there_is_room_to_type(
    at: Callable[..., Any],
) -> None:
    with at("?view=stacks", 390, touch=True) as page:
        page.locator(f"button[aria-label='Options for {LONG_CATEGORY}']").click()
        page.get_by_role("menuitem", name="Add a card here").click()
        chip = page.locator(".quickrow .addto")
        expect(chip).to_be_visible()
        settled(page)
        row, typed = box(page.locator(".quickrow")), box(page.locator("#quick"))
        assert typed["y"] >= box(chip)["b"]
        assert typed["w"] >= row["w"] - 1, (typed, row)


def test_a_phone_says_how_to_move_a_card_once_at_the_top_not_under_every_category(
    at: Callable[..., Any],
) -> None:
    with at("?view=stacks", 390, touch=True) as page:
        hint = page.locator(".movehint")
        expect(hint).to_be_visible()
        expect(page.get_by_text("to move it")).to_have_count(1)
        assert box(hint)["b"] <= box(page.locator(".deckview .stack"))["y"]
        under = page.locator(".stackhead .meta").evaluate_all(
            "es => es.map(e => getComputedStyle(e, '::after').content)"
        )
        assert len(under) > 3 and set(under) == {"none"}, under


def test_with_a_mouse_the_phone_sheets_size_buttons_are_as_tall_as_its_selects(
    at: Callable[..., Any],
) -> None:
    with at("?view=stacks", 390) as page:
        page.locator(".toolbar .viewbtn").click()
        sheet = page.locator(".viewsheet")
        expect(sheet.locator(".sizeseg button")).to_have_count(3)
        settled(page)
        select = sheet.locator(".vrow .msel-btn, .vrow select:not(.msel-native)")
        tall = box(select)["h"]
        sizes = [box(sheet.locator(".sizeseg button").nth(i))["h"] for i in range(3)]
        assert tall >= 44
        assert all(h >= tall - 0.5 for h in sizes), (sizes, tall)


def test_the_icon_in_a_toolbar_select_grows_with_the_text_and_stays_clear_of_the_words(
    at: Callable[..., Any],
) -> None:
    seen = {}
    for zoom in (100, 200):
        with at("?view=stacks", 1280, zoom=zoom) as page:
            field = page.locator(".toolbar .views .sel").first
            icon = box(field.locator("> svg"))
            words = box(field.locator(".msel-txt"))
            assert words["x"] >= icon["r"] - 0.5, (zoom, icon, words)
            seen[zoom] = icon["w"]
    assert seen[200] >= 1.8 * seen[100], seen


@pytest.mark.parametrize("fails", [False, True], ids=["still-loading", "cannot-load"])
def test_the_add_preview_keeps_the_cards_shape_when_its_picture_is_not_there(
    at: Callable[..., Any], fails: bool
) -> None:
    held: list[Any] = []
    with at("?view=stacks", 1280) as page:
        page.route("https://cards.scryfall.io/**", lambda r: r.abort() if fails else held.append(r))
        page.locator("#quick").fill("Sol Ring")
        page.locator("#quick").press("Escape")
        page.locator("#quick").press("Enter")
        shown = page.locator(".addpreview .appic > *:visible")
        expect(shown).to_have_count(1)
        if fails:
            expect(shown).to_have_class("ph img-fallback")
        settled(page)
        shape = box(shown)
        assert shape["w"] > 100
        assert abs(shape["h"] / shape["w"] - 88 / 63) < 0.02, shape
