from __future__ import annotations

from collections.abc import Iterator

import pytest

from mtg_gateway.cards import card_html

from .test_cards_browser import SCAN, STATS, _route
from .test_cards_browser import _open as _open_sized
from .test_kept_proposal_card_2_browser import browser, page
from .test_track_a_cards_browser import DONE, WAITING, WAITING_META
from .test_track_a_cards_browser import _open as _open_hosted
from .waits import resize, sized

pytest.importorskip("playwright")

__all__ = ["browser", "page"]

LOOK = """b => { const s = getComputedStyle(b);
  return [b.disabled, s.opacity, s.color, s.backgroundColor, s.borderTopColor, s.borderTopStyle]; }"""


@pytest.fixture
def stats_page(page) -> Iterator[object]:
    _route(page)
    resize(page, {"width": 336, "height": 900})
    yield page


def _waiting(page, data: dict | None = None, **replies: dict):
    result = {"structuredContent": data or WAITING, "_meta": WAITING_META}
    card = _open_hosted(page, card_html("waiting-card"), result, replies)
    card.locator("#row-p1").wait_for()
    return card


def _stats(page, stats: dict):
    card = _open_sized(page, "stats-card", {"structuredContent": {**STATS, "stats": stats}}, width=320)
    card.locator("#curve .col").first.wait_for()
    return card


def test_the_flagged_rows_pill_is_filled_with_the_cards_own_colour(page) -> None:
    _route(page)
    card = _open_sized(page, "scan-card", {"structuredContent": SCAN})
    pill = card.locator(".row.flag .pill").first
    pill.wait_for()
    fill = "e => getComputedStyle(e).backgroundColor"
    assert pill.evaluate(fill) == card.locator("#card").evaluate(fill)
    assert pill.evaluate(fill) != card.locator(".row.flag").first.evaluate(fill)


def test_the_curve_box_grows_around_its_counts_and_labels_at_large_text(stats_page) -> None:
    card = _stats(stats_page, STATS["stats"])
    card.locator("html").evaluate(sized("e => { e.style.fontSize = '200%'; }"))
    out = card.locator("#curve").evaluate(
        "box => { const b = box.getBoundingClientRect();"
        " return [...box.querySelectorAll('.n, .mv')].filter(e => { const r = e.getBoundingClientRect();"
        " return r.top < b.top - 1 || r.bottom > b.bottom + 1; }).length; }"
    )
    assert out == 0


def test_a_colours_counts_wrap_so_its_bar_never_collapses_or_overflows(stats_page) -> None:
    card = _stats(stats_page, STATS["stats"])
    card.locator("html").evaluate(sized("e => { e.style.fontSize = '200%'; }"))
    for row in card.locator("#colours li").all():
        bar = row.locator(".track").bounding_box()
        counts = row.locator(".v").bounding_box()
        assert bar["width"] >= 100, bar
        assert counts["y"] >= bar["y"] + bar["height"], (bar, counts)


def test_a_card_from_an_older_chat_still_shows_its_colour_counts(stats_page) -> None:
    old = {k: v for k, v in STATS["stats"].items() if k not in ("color_pips", "color_identity")}
    card = _stats(stats_page, {**old, "colour_pips": {"G": 30}, "colour_identity": ["G", "W"]})
    rows = card.locator("#colours li")
    rows.first.wait_for()
    assert rows.count() == 4
    assert card.locator("#colours li:has(.fill.W)").count() == 1
    assert "30" in card.locator("#colours li:has(.fill.G)").inner_text()


def test_a_locked_button_on_the_waiting_card_keeps_its_own_look(page) -> None:
    card = _waiting(page)
    button = card.locator("#row-p1 .btns button").first
    card.locator("#apply-all:enabled").wait_for()
    ready = button.evaluate(LOOK)
    button.evaluate("b => { b.disabled = true; }")
    locked = button.evaluate(LOOK)
    assert ready[0] is False and locked[0] is True and locked[1] == "1"
    assert locked[1:] == ready[1:]


@pytest.mark.parametrize("left", [0, 1], ids=["nothing-left-out", "one-left-out"])
def test_the_waiting_card_names_the_change_apply_all_leaves_out(page, left: int) -> None:
    card = _waiting(page, {**WAITING, "left_out": left, "left_out_nos": [9] if left else []})
    assert ("#9" in card.locator("#note").inner_text()) is bool(left)


def test_apply_all_on_the_waiting_card_comes_last_at_the_right(page) -> None:
    card = _waiting(page)
    all_box = card.locator("#apply-all").bounding_box()
    review = card.locator("#actions a").bounding_box()
    assert review["x"] < all_box["x"]


def test_a_refused_undo_on_the_waiting_card_shows_the_gateways_own_words(page) -> None:
    words = "Two later changes would go back too, says Zed."
    card = _waiting(page, confirm_waiting=DONE, undo_proposal={"ok": False, "message": words})
    card.locator("#apply-all:enabled").click()
    card.locator("#go:enabled").click()
    card.locator("#res-list button").click()
    card.locator("#status.err").wait_for(timeout=5_000)
    assert card.locator("#status").inner_text().replace("\xa0", " ") == words
