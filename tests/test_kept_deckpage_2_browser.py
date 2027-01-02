from __future__ import annotations

from collections.abc import Iterator

import pytest

from .test_kept_companion_settings_deck_extras_browser import box, chromium
from .test_kept_deckpage_1_browser import THEIRS, _seed, visit
from .test_printing_picker_browser import Server
from .waits import expect, redrawn

pytest.importorskip("playwright")

__all__ = ["chromium", "visit"]

LONG_CATEGORY = "Equipment and other artifacts that speed up the early game"


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Server, str]]:
    server = Server(tmp_path_factory.mktemp("toolbar"), writes=True)
    _seed(server.ark)
    deck = server.ark.decks[42]
    deck["categories"].append(
        {"name": LONG_CATEGORY, "isPremier": False, "includedInDeck": True, "includedInPrice": True}
    )
    ring = next(c for c in deck["cards"] if c["card"]["oracleCard"]["name"] == "Sol Ring")
    ring["categories"] = [LONG_CATEGORY]
    server.start()
    try:
        yield server, server.sign_in_and_link()
    finally:
        server.stop()


def fields(page) -> list[dict]:
    found = page.locator(".toolbar form.views > .field:visible")
    return [box(found.nth(i)) for i in range(found.count())]


def per_row(seen: list[dict]) -> list[int]:
    rows: dict[int, int] = {}
    for one in seen:
        rows[round(one["y"])] = rows.get(round(one["y"]), 0) + 1
    return [rows[at] for at in sorted(rows)]


@pytest.mark.parametrize("width", [390, 500])
def test_without_scripts_a_phone_shows_the_view_boxes_two_a_row_never_three(visit, width: int) -> None:
    page = visit("/decks/42", width, scripts=False)
    seen = per_row(fields(page))
    assert len(seen) >= 2 and seen[0] == 2 and max(seen) == 2, seen


@pytest.mark.parametrize("view", ["list", "grid"])
def test_a_wide_toolbar_holds_every_view_box_on_one_row(visit, view: str) -> None:
    page = visit(f"/decks/42?view={view}", 1280)
    seen = fields(page)
    assert len(seen) == (5 if view == "grid" else 4), seen
    assert max(s["y"] for s in seen) < min(s["b"] for s in seen), seen


def test_another_members_view_boxes_take_the_whole_toolbar(visit) -> None:
    page = visit(f"/decks/{THEIRS}", 1280)
    expect(page.locator(".toolbar form.quick")).to_have_count(0)
    controls = box(page.locator(".toolbar .controls"))
    views = box(page.locator(".toolbar form.views"))
    assert abs(views["w"] - controls["w"]) <= 1, (controls, views)


def test_post_comment_sits_at_the_right_of_its_form(visit) -> None:
    page = visit("/decks/42", 1280)
    button = page.locator(".comments form.newcomment .racts > button")
    expect(button).to_be_visible()
    form, taken = box(page.locator(".comments form.newcomment")), box(button)
    assert abs(taken["r"] - form["r"]) <= 1 and taken["w"] < form["w"] / 2, (form, taken)


def test_undo_wrapped_under_the_name_box_shares_out_its_whole_line(visit) -> None:
    page = visit("/decks/42", 700, 21)
    page.locator("#quick").press_sequentially("sol r", delay=20)
    page.locator("[role=option]").first.wait_for()
    page.locator("#quick").press("Enter")
    page.locator(".mtgbox.addbox-preview .acts :is(.primary, .btn-primary)").click()
    expect(page.locator(".mtgbox-scrim")).to_have_count(0)
    undo = page.locator(".toolbar .histtools > button", has_text="Undo")
    expect(undo).to_be_visible()
    redrawn(page)
    name = box(page.locator(".toolbar .quickrow > .suggest"))
    taken = box(undo)
    assert taken["y"] >= name["b"], (name, taken)
    ends = undo.evaluate(
        "u => { const q = u.closest('.quickrow').getBoundingClientRect(), own = u.getBoundingClientRect();"
        " const line = [...u.closest('.quickrow').querySelectorAll('button, a.btn')]"
        ".map(b => b.getBoundingClientRect())"
        ".filter(r => r.width && r.top < own.bottom && r.bottom > own.top);"
        " return [Math.min(...line.map(r => r.left)) - q.left,"
        " q.right - Math.max(...line.map(r => r.right))]; }"
    )
    assert max(map(abs, ends)) <= 1, ends


def test_a_long_category_name_shows_whole_in_its_chip_and_leaves_the_add_row_its_room(visit) -> None:
    page = visit("/decks/42?view=stacks", 1280)
    page.locator(f".stack[data-group='{LONG_CATEGORY}'] .stackhead .kebab").click()
    page.locator("[role=menuitem]:visible", has_text="Add a card here").click()
    words = page.locator("form.quick .addto .t")
    expect(words).to_contain_text(LONG_CATEGORY)
    redrawn(page)
    assert box(page.locator("form.quick .addto"))["w"] < box(page.locator(".toolbar .quickrow"))["w"] / 2
