from __future__ import annotations

import re
from typing import Any

import pytest

from .test_fixall_g7_scan_browser import _clear_note, _open_saved
from .test_scan_kept_lists_browser import _named
from .test_scan_lost_cards_browser import (  # noqa: F401
    OWNER,
    Scan,
    _empty_binder,
    _in_binder,
    _to_binder,
    scan,
    shared,
)
from .waits import poll

ADD = re.compile("/collection/api/add")
ITEMS = "window.__scan.state.items"
PRINT = f"([i, c]) => window.__scan.choosePrinting({ITEMS}[i], c)"
SUMMARY = "(t) => document.querySelector('#summary').innerText.replace(/\\u00a0/g, ' ').includes(t)"


def _print(scan: Scan, i: int, set_code: str) -> None:  # noqa: F811
    scan.page.evaluate(PRINT, [i, scan.card("Sol Ring", set_code)])


def _open_list(scan: Scan) -> None:  # noqa: F811
    scan.tab("Camera")
    scan.tab("List")


def _copies(scan: Scan) -> dict[str, int]:  # noqa: F811
    out: dict[str, int] = {}
    for rows in scan.server.ark.collections.values():
        for r in rows.values():
            code = r["card"]["edition"]["editioncode"]
            out[code] = out.get(code, 0) + r["quantity"]
    return out


def test_cards_scanned_after_the_number_was_lowered_are_added(scan: Scan) -> None:  # noqa: F811
    _empty_binder(scan)
    scan.add("Sol Ring", "c21", 2)
    scan.tab("List")
    _to_binder(scan)
    _clear_note(scan)
    scan.page.evaluate(f"() => {{ {ITEMS}[0].quantity = 1; }}")
    scan.add("Sol Ring", "c21", 1)
    _open_list(scan)
    assert "Saved 1 card (1 copy)" in _to_binder(scan)
    assert _in_binder(scan) == 3


def test_undo_after_two_rows_became_one_frees_the_right_row(scan: Scan) -> None:  # noqa: F811
    _empty_binder(scan)
    scan.add("Sol Ring", "ltc", 2)
    scan.tab("List")
    _to_binder(scan)
    _print(scan, 0, "c21")
    scan.add("Sol Ring", "ltc", 1)
    _print(scan, 0, "ltc")
    assert scan.page.evaluate(f"() => {ITEMS}.map((i) => i.quantity)") == [3]
    scan.page.locator("#list-msg").get_by_role("button", name="Undo").click()
    scan.page.locator("#list-msg", has_text="Taken out of your binder again").wait_for()
    assert _in_binder(scan) == 0
    _open_list(scan)
    assert "Saved 1 card (3 copies)" in _to_binder(scan)
    assert _in_binder(scan) == 3


def test_a_printing_changed_while_the_save_runs_is_still_added(scan: Scan) -> None:  # noqa: F811
    _empty_binder(scan)
    scan.add("Sol Ring", "ltc", 2)
    scan.tab("List")

    def change_meanwhile(route: Any) -> None:
        answer = route.fetch()
        _print(scan, 0, "c21")
        route.fulfill(response=answer)

    scan.page.route(ADD, change_meanwhile, times=1)
    _to_binder(scan)
    before = _copies(scan)
    assert list(before.values()) == [2]
    _open_list(scan)
    assert "Saved 1 card (2 copies)" in _to_binder(scan)
    after = _copies(scan)
    assert sum(after.values()) == 4


def test_the_cards_a_stopped_save_added_are_not_added_again(scan: Scan) -> None:  # noqa: F811
    _empty_binder(scan)
    scan.add("Sol Ring", "c21", 3)
    scan.add("Cultivate", "msc", 2)
    scan.tab("List")

    def stop_after_one(route: Any) -> None:
        body = route.request.post_data_json
        first = route.fetch(post_data={**body, "items": body["items"][:1]}).json()
        route.fulfill(
            status=503,
            headers={"X-MTG-Answered": "1"},
            json={
                "ok": False,
                "error": "unavailable",
                "message": "Archidekt can't be reached.",
                "may_have_changed": True,
                "added": first["added"],
            },
        )

    scan.page.route(ADD, stop_after_one, times=1)
    assert "can't be reached" in _to_binder(scan)
    assert _in_binder(scan) == 3
    _clear_note(scan)
    assert "Saved 1 card (2 copies)" in _to_binder(scan)
    assert _in_binder(scan) == 5


def test_a_refusal_whose_answer_was_lost_is_not_told_again(scan: Scan) -> None:  # noqa: F811
    _empty_binder(scan)
    scan.add("Sol Ring", "c21", 3)
    scan.tab("List")
    asked: list[str] = []

    def answer(route: Any) -> None:
        asked.append(route.request.headers["x-save-id"])
        if len(set(asked)) > 1:
            route.continue_()
        elif len(asked) <= 3:
            route.abort("connectionreset")
        else:
            refusal = {"ok": False, "error": "unavailable", "message": "Archidekt can't be reached."}
            route.fulfill(status=503, headers={"X-MTG-Answered": "again"}, json=refusal)

    scan.page.route(ADD, answer)
    assert "not known whether" in _to_binder(scan)
    _clear_note(scan)
    assert "Saved 1 card (3 copies)" in _to_binder(scan)
    assert _in_binder(scan) == 3 and len(set(asked)) == 2


@pytest.mark.parametrize(
    "line",
    [
        "Sideboard: 2 Sol Ring",
        "Sideboard 2 Sol Ring",
        "Cards: 3 Sol Ring",
        "Sideboard: 2 Land Tax",
        "Sideboard: 2 Land's Edge",
    ],
)
def test_a_line_that_names_a_card_after_a_heading_word_stays_in_the_field(scan: Scan, line: str) -> None:  # noqa: F811
    scan.paste(f"1 Cultivate\n{line}\nTotal: 1 card\nTotal 100 cards (42 Unique)\nSideboard (15)")
    assert scan.listed() == [[1, "Cultivate", "msc", ""]]
    assert scan.pasted() == line


def _saved_with_marks(scan: Scan, name: str) -> None:  # noqa: F811
    def told() -> bool:
        ids = [x["id"] for x in scan.service.list_sessions(OWNER) if x["name"] == name]
        items = scan.service.get_session(OWNER, ids[0])["items"] if ids else []
        return any((i.get("in_binder") or {}).get("n") == 3 for i in items)

    poll(scan.page, told)


@pytest.mark.parametrize("way", ["not deleted", "saved meanwhile", "another opened"])
def test_a_saved_scan_always_learns_what_is_in_the_binder(scan: Scan, way: str) -> None:  # noqa: F811
    _empty_binder(scan)
    if way == "another opened":
        scan.store("Other", "Cultivate", "msc")
    scan.add("Sol Ring", "c21", 3)
    _named(scan, "Box")
    scan.tab("List")
    if way == "saved meanwhile":

        def save_meanwhile(route: Any) -> None:
            answer = route.fetch()
            with scan.page.expect_request(re.compile("/scan/api/sessions$")):
                scan.page.evaluate("() => { document.querySelector('#save-btn').click(); }")
            route.fulfill(response=answer)

        scan.page.route(ADD, save_meanwhile, times=1)
    else:
        scan.save()
        _clear_note(scan)
    if way == "not deleted":
        refusal = {"ok": False, "error": "unavailable", "message": "Busy."}
        scan.page.route(
            re.compile("/scan/api/sessions/scan_"),
            lambda r: (
                r.fulfill(status=503, headers={"X-MTG-Answered": "1"}, json=refusal)
                if r.request.method == "DELETE"
                else r.fallback()
            ),
        )
    if way == "another opened":

        def open_meanwhile(route: Any) -> None:
            answer = route.fetch()
            _open_saved(scan, "Other")
            route.fulfill(response=answer)

        scan.page.route(ADD, open_meanwhile, times=1)
    scan.page.get_by_role("button", name="Save to binder").click()
    _saved_with_marks(scan, "Box")
    assert _in_binder(scan) == 3


def test_prices_that_could_not_be_read_are_not_called_missing(scan: Scan) -> None:  # noqa: F811
    refusal = {"ok": False, "error": "unavailable"}
    scan.page.route("**/scan/api/prices", lambda r: r.fulfill(status=503, json=refusal))
    unread = {k: v for k, v in scan.card("Sol Ring", "c21").items() if k != "prices"}
    priced = {**scan.card("Cultivate", "msc"), "prices": {"usd": "2.00"}}
    scan.page.evaluate(
        """([a, b]) => { window.__scan.addItem({status: 'printing', card: a}, 3);
        window.__scan.addItem({status: 'printing', card: b}, 1); }""",
        [unread, priced],
    )
    scan.tab("List")
    scan.page.wait_for_function(SUMMARY, arg="$2.00 (3 with a price that could not be read)")


def test_the_prices_of_a_very_long_list_are_read_in_parts(scan: Scan) -> None:  # noqa: F811
    asked: list[int] = []

    def answer(route: Any) -> None:
        cards = route.request.post_data_json["cards"]
        asked.append(len(cards))
        if len(cards) > 500:
            route.fulfill(status=400, json={"ok": False, "error": "invalid"})
        else:
            route.fulfill(json={"ok": True, "prices": {c["id"]: {"usd": "1.00"} for c in cards}})

    scan.page.route("**/scan/api/prices", answer)
    card = {k: v for k, v in scan.card("Sol Ring", "c21").items() if k != "prices"}
    scan.page.evaluate(
        """(c) => { const s = window.__scan.state;
        for (let i = 0; i < 600; i += 1) s.items.push({quantity: 1, name: c.name, status: 'printing',
          foil: false, card: Object.assign({}, c,
            {scryfall_id: '00000000-0000-4000-8000-' + String(i).padStart(12, '0')})});
        window.__scan.addItem({status: 'not_found', name: 'Qwxyz', card: null}, 1); }""",
        card,
    )
    scan.tab("List")
    scan.page.wait_for_function(SUMMARY, arg="$600.00 (1 without a price)")
    assert sum(asked) == 600


@pytest.mark.parametrize("known", [False, True])
def test_p2_the_hint_for_an_assistant_needs_an_assistant(
    scan: Scan,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    known: bool,
) -> None:
    if known:
        clients = [{"client_id": "chatgpt-test", "name": "ChatGPT", "last_issued_at": 1}]
        monkeypatch.setattr(scan.server.app.state.gateway.db, "user_clients", lambda sub: clients)
    scan.again()
    scan.add("Sol Ring", "c21", 1)
    scan.tab("List")
    said = scan.save()
    assert ("In Claude or ChatGPT, say" in said) is known, said
    assert said.startswith("Saved as")


def test_p15_a_card_known_only_by_name_is_any_printing(scan: Scan) -> None:  # noqa: F811
    scan.paste("1 Cultivate")
    scan.add("Sol Ring", "c21", 1)
    scan.add("Sol Ring", "ltc", 1, status="exact", input={"name": "Sol Ring", "set": "ltc"})
    scan.tab("List")
    tags = scan.page.locator("#items .setcode")
    assert [t.upper() for t in tags.all_inner_texts()] == ["ANY PRINTING", "C21 263", "LTC 284"]
    first = scan.page.locator("#items .setbtn").first
    assert "now any printing" in (first.get_attribute("aria-label") or "")
    _named(scan, "Box")
    scan.tab("List")
    scan.save()
    scan.page.evaluate("() => localStorage.clear()")
    page = scan.page.context.new_page()
    scan.page.close()
    scan.page = scan.open(page)
    _open_saved(scan, "Box")
    assert [t.upper() for t in tags_of(scan)] == ["ANY PRINTING", "C21 263", "LTC 284"]
    scan.page.evaluate(PRINT, [0, scan.card("Cultivate", "msc")])
    _open_list(scan)
    assert tags_of(scan)[0].upper().startswith("MSC ")


def tags_of(scan: Scan) -> list[str]:  # noqa: F811
    return scan.page.locator("#items .setcode").all_inner_texts()


def _change(scan: Scan, i: int, quantity: int) -> None:  # noqa: F811
    scan.page.evaluate(f"([i, n]) => {{ {ITEMS}[i].quantity = n; }}", [i, quantity])


def _save_all(scan: Scan) -> str:  # noqa: F811
    _open_list(scan)
    return _to_binder(scan)


def test_a_card_that_joins_a_lowered_row_is_added(scan: Scan) -> None:  # noqa: F811
    _empty_binder(scan)
    scan.add("Sol Ring", "c21", 2)
    _save_all(scan)
    _change(scan, 0, 1)
    scan.add("Sol Ring", "ltc", 1)
    _print(scan, 1, "c21")
    assert "(1 copy)" in _save_all(scan)
    assert _in_binder(scan) == 3


def test_a_lowered_row_that_joins_new_cards_hides_none_of_them(scan: Scan) -> None:  # noqa: F811
    _empty_binder(scan)
    scan.add("Sol Ring", "c21", 3)
    _save_all(scan)
    _print(scan, 0, "ltc")
    scan.add("Sol Ring", "c21", 2)
    _change(scan, 0, 1)
    _print(scan, 0, "c21")
    assert "(2 copies)" in _save_all(scan)
    assert _in_binder(scan) == 5


def test_a_card_scanned_while_the_save_of_a_lowered_row_runs_is_added(scan: Scan) -> None:  # noqa: F811
    _empty_binder(scan)
    scan.add("Sol Ring", "c21", 3)

    def lower_and_scan(route: Any) -> None:
        answer = route.fetch()
        _change(scan, 0, 1)
        scan.add("Sol Ring", "c21", 1)
        route.fulfill(response=answer)

    scan.page.route(ADD, lower_and_scan, times=1)
    _save_all(scan)
    assert _in_binder(scan) == 3
    assert "(1 copy)" in _save_all(scan)
    assert _in_binder(scan) == 4


def test_a_saved_scan_with_unsaved_changes_learns_what_is_in_the_binder(scan: Scan) -> None:  # noqa: F811
    _empty_binder(scan)
    scan.add("Sol Ring", "c21", 3)
    _named(scan, "Box")
    scan.tab("List")
    scan.save()
    _clear_note(scan)
    scan.add("Sol Ring", "c21", 1)
    refusal = {"ok": False, "error": "unavailable", "message": "Busy."}
    scan.page.route(
        re.compile("/scan/api/sessions/scan_"),
        lambda r: (
            r.fulfill(status=503, headers={"X-MTG-Answered": "1"}, json=refusal)
            if r.request.method == "DELETE"
            else r.fallback()
        ),
    )
    _save_all(scan)
    assert _in_binder(scan) == 4
    _saved_with_marks(scan, "Box")


def test_a_scan_opened_again_during_the_save_learns_what_is_in_the_binder(scan: Scan) -> None:  # noqa: F811
    _empty_binder(scan)
    scan.store("Other", "Cultivate", "msc")
    scan.add("Sol Ring", "c21", 3)
    _named(scan, "Box")
    scan.tab("List")
    scan.save()
    _clear_note(scan)

    def away_and_back(route: Any) -> None:
        answer = route.fetch()
        _open_saved(scan, "Other")
        _open_saved(scan, "Box")
        route.fulfill(response=answer)

    scan.page.route(ADD, away_and_back, times=1)
    scan.page.get_by_role("button", name="Save to binder").click()
    poll(scan.page, lambda: scan.page.evaluate(f"() => ({ITEMS}[0].in_binder || {{}}).n === 3"))
    assert "saved to your binder already" in _save_all(scan)
    assert _in_binder(scan) == 3
