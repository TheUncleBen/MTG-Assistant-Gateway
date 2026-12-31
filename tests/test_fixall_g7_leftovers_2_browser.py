from __future__ import annotations

import re
from typing import Any

import pytest

from .test_fixall_g7_leftovers_browser import (
    ADD,
    ITEMS,
    _open_list,
    _print,
    _save_all,
    _saved_with_marks,
    tags_of,
)
from .test_fixall_g7_scan_browser import _clear_note
from .test_scan_kept_lists_browser import _copy, _named
from .test_scan_lost_cards_browser import (  # noqa: F401
    Scan,
    _empty_binder,
    _in_binder,
    _to_binder,
    scan,
    shared,
)
from .waits import poll


def test_a_refusal_that_may_have_added_cards_is_never_sent_again(scan: Scan) -> None:  # noqa: F811
    _empty_binder(scan)
    scan.add("Sol Ring", "c21", 3)
    scan.tab("List")
    asked: list[str] = []

    def answer(route: Any) -> None:
        asked.append(route.request.headers["x-save-id"])
        if len(asked) <= 3:
            route.abort("connectionreset")
        else:
            refusal = {
                "ok": False,
                "error": "unavailable",
                "message": "It may be in.",
                "may_have_changed": True,
            }
            route.fulfill(status=503, headers={"X-MTG-Answered": "again"}, json=refusal)

    scan.page.route(ADD, answer)
    _to_binder(scan)
    _clear_note(scan)
    assert "It may be in." in _to_binder(scan)
    assert len(set(asked)) == 1


@pytest.fixture
def box(scan: Scan) -> Scan:  # noqa: F811
    _empty_binder(scan)
    scan.add("Sol Ring", "c21", 3)
    scan.add("Cultivate", "msc", 1)
    _named(scan, "Box")
    scan.tab("List")
    scan.save()
    _clear_note(scan)
    refusal = {"ok": False, "error": "unavailable", "message": "Busy."}
    scan.page.route(
        re.compile("/scan/api/sessions/scan_"),
        lambda r: (
            r.fulfill(status=503, headers={"X-MTG-Answered": "1"}, json=refusal)
            if r.request.method == "DELETE"
            else r.fallback()
        ),
    )
    return scan


def _reopen(scan: Scan) -> None:  # noqa: F811
    scan.tab("Sessions")
    scan.page.locator("ul.sessions a", has_text="Box").click()
    unsaved = scan.page.get_by_role("button", name="Open without saving")
    poll(scan.page, lambda: unsaved.is_visible() or scan.page.locator("#session-name").is_visible())
    if unsaved.is_visible():
        unsaved.click()
    scan.page.locator("#session-name").wait_for()


def test_the_marks_of_a_saved_scan_are_not_lowered_by_the_open_list(box: Scan) -> None:
    _save_all(box)
    _saved_with_marks(box, "Box")
    box.page.evaluate("() => { const s = window.__scan.state; s.items[0].quantity = 1; s.dirty = true; }")
    box.add("Sol Ring", "c21", 1)
    assert "(1 copy)" in _save_all(box)
    _reopen(box)
    assert "saved to your binder already" in _save_all(box)
    assert _in_binder(box) == 5


def test_a_row_removed_while_the_save_runs_is_still_known_to_the_saved_scan(box: Scan) -> None:
    def remove(route: Any) -> None:
        answer = route.fetch()
        box.page.evaluate("() => { const s = window.__scan.state; s.items.splice(0, 1); s.dirty = true; }")
        route.fulfill(response=answer)

    box.page.route(ADD, remove, times=1)
    _save_all(box)
    _saved_with_marks(box, "Box")
    _reopen(box)
    assert "saved to your binder already" in _save_all(box)
    assert _in_binder(box) == 4


@pytest.mark.parametrize(
    "line",
    [
        "Total: 100 cards total",
        "Total 100 cards in deck",
        "Total: 60 mainboard",
        "Total: 60 main deck",
        "Total: 23 EUR",
        "Sideboard: 15 cards • 3 unique",
        "Total: 60 cards – 24 lands",
    ],
)
def test_a_line_of_counts_is_a_heading(line: str) -> None:
    from mtg_gateway.scan.service import is_heading

    assert is_heading(line)


@pytest.mark.parametrize("way", ["picture", "printing chosen"])
def test_p15_a_known_printing_that_joins_a_name_only_row_is_told(scan: Scan, way: str) -> None:  # noqa: F811
    scan.add("Sol Ring", "c21", 1, status="exact", input={"name": "Sol Ring"})
    if way == "picture":
        scan.add("Sol Ring", "c21", 1, status="printing", input={})
    else:
        scan.add("Sol Ring", "ltc", 1, status="exact", input={"name": "Sol Ring"})
        _print(scan, 1, "c21")
    _open_list(scan)
    assert [t.upper() for t in tags_of(scan)] == ["C21 263"]


def test_a_scan_whose_marks_never_arrive_says_that_it_could_not_be_opened(box: Scan) -> None:
    held: list[Any] = []

    def hold(route: Any) -> None:
        if route.request.method == "PUT":
            held.append(route)
        else:
            route.fallback()

    box.page.route(re.compile("/scan/api/sessions/scan_"), hold)
    _save_all(box)
    poll(box.page, lambda: bool(held))
    box.tab("Sessions")
    box.page.locator("ul.sessions a", has_text="Box").click()
    box.page.get_by_text("the gateway is still noting what is in your binder").wait_for(timeout=15_000)
    for route in held:
        route.continue_()


def test_a_scan_opened_again_waits_for_its_marks(box: Scan) -> None:
    held: list[Any] = []

    def hold(route: Any) -> None:
        if route.request.method == "PUT" and not held:
            held.append(route)
        else:
            route.fallback()

    box.page.route(re.compile("/scan/api/sessions/scan_"), hold)
    _save_all(box)
    poll(box.page, lambda: bool(held))
    box.page.evaluate("() => { window.__scan.state.dirty = true; }")
    box.tab("Sessions")
    box.page.locator("ul.sessions a", has_text="Box").click()
    box.page.get_by_role("button", name="Open without saving").click()
    box.page.evaluate("() => { window.__was = window.__scan.state.scan; }")
    held[0].continue_()
    box.page.wait_for_function("() => window.__scan.state.scan !== window.__was")
    assert "saved to your binder already" in _save_all(box)
    assert _in_binder(box) == 4


def test_a_busy_answer_after_a_lost_one_is_not_called_a_lost_connection(scan: Scan) -> None:  # noqa: F811
    _empty_binder(scan)
    scan.add("Sol Ring", "c21", 3)
    scan.tab("List")
    asked: list[str] = []
    said = "Three changes of yours are still running. Try again in a moment."

    def answer(route: Any) -> None:
        asked.append(route.request.headers["x-save-id"])
        if len(asked) <= 3:
            route.abort("connectionreset")
        elif len(asked) == 4:
            route.fulfill(status=429, json={"ok": False, "error": "busy", "message": said})
        else:
            route.continue_()

    scan.page.route(ADD, answer)
    assert "The connection was lost" in _to_binder(scan)
    _clear_note(scan)
    told = _to_binder(scan)
    assert "no clear answer" in told and "not known whether" in told and "connection" not in told
    _clear_note(scan)
    assert "Saved 1 card (3 copies)" in _to_binder(scan)
    assert _in_binder(scan) == 3 and len(set(asked)) == 1


def test_p15_an_older_saved_card_keeps_its_printing_and_a_named_one_that_joins_is_told(
    scan: Scan,  # noqa: F811
) -> None:
    named = {"status": "exact", "input": {"name": "Sol Ring", "set": "c21"}}
    scan.add("Sol Ring", "c21", 1, status="exact", input={"name": "Sol Ring"})
    scan.tab("List")
    assert tags_of(scan) == ["any printing"]
    scan.add("Sol Ring", "c21", 1, **named)
    _open_list(scan)
    assert [t.upper() for t in tags_of(scan)] == ["C21 263"]
    scan.page.evaluate(f"() => {{ delete {ITEMS}[0].set_named; }}")
    _open_list(scan)
    assert [t.upper() for t in tags_of(scan)] == ["C21 263"]


def test_a_copied_list_says_that_both_lists_are_added(scan: Scan) -> None:  # noqa: F811
    scan.add("Sol Ring", "c21", 2)
    copy = _copy(scan)
    copy.get_by_role("button", name="Copy it here").click()
    copy.get_by_text("If you save both lists to your binder, their cards are added twice.").wait_for()
    assert scan.listed(copy) == [[2, "Sol Ring", "c21", ""]]


def test_the_scan_page_says_deck_list_in_two_words(scan: Scan) -> None:  # noqa: F811
    scan.add("Sol Ring", "c21", 1)
    scan.tab("Type")
    assert scan.page.get_by_label("Paste a deck list").count() == 1
    scan.tab("List")
    assert scan.page.get_by_role("button", name="Copy deck list").count() == 1
    assert "decklist" not in scan.page.locator("body").inner_text().lower()


@pytest.mark.parametrize("text", [1, 2])
def test_a_shrunk_title_stays_level_with_the_x(text: int) -> None:
    from playwright.sync_api import sync_playwright

    from . import ui_cards as C
    from . import ui_matrix as M
    from .waits import frame, settled

    key, tool, result, ready, routes, then = next(c for c in C.cases() if c[0] == "deck-detail")
    look = """() => { const r = document.createRange(), h = document.querySelector('#dname');
      r.selectNodeContents(h); const q = r.getClientRects()[0], b = document.querySelector('#close');
      const x = b.getBoundingClientRect(), z = parseFloat(getComputedStyle(h).zoom);
      return [(q.top + q.bottom) / 2, (x.top + x.bottom) / 2, z]; }"""
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 336, "height": 780})
        card = C._open(page, key, tool, result, routes, 320, "light")
        card.locator(ready).first.wait_for(timeout=15_000)
        inner = page.frames[1]
        settled(inner)
        then(card)
        if text != 1:
            inner.evaluate(M.TEXT_SCALE, text)
        inner.evaluate(
            "() => { document.querySelector('#dname').textContent = 'Asmoranomardicadaistinaculdacarum'; }"
        )
        settled(inner)
        frame(inner)
        name, close, zoom = inner.evaluate(look)
        browser.close()
    assert zoom < 1 and abs(name - close) <= 1.5, (name, close, zoom)
