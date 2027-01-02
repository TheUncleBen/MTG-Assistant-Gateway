from __future__ import annotations

import csv
import io
from typing import Any

import pytest

from mtg_gateway.archidekt_csv import parse_export
from mtg_gateway.collection import LeftOutFiles, binder_csv, left_out_csv, parse_collection_import
from mtg_gateway.decks import DeckError

from .conftest import Stack
from .test_kept_binder_hub_browser import chromium  # noqa: F401
from .test_one_binder import SUB
from .test_round8_g5_browser import _take_off, seed_binder, site  # noqa: F401
from .test_round8_g5_watch import _again, _cards, _hub, _plain, _row
from .test_round8_g5_watch import b as b
from .test_watchlist import _post, stack_options  # noqa: F401
from .waits import redrawn, settled

TWIN = "You already have a list called “Wants”. Two names can't differ only in capitals."


@pytest.mark.parametrize("name", ["wants", "WANTS"])
async def test_n73_a_second_list_that_differs_only_in_capitals_is_refused(b, stack: Stack, name: str) -> None:
    svc = stack.gw.prices
    _cards(stack, ("w1", "Sol Ring"))
    svc.create_list(SUB, "Wants")
    svc.create_list(SUB, "Trades")
    r = await _post(b, "/binder", {"action": "newlist", "name": name, "back": "/binder"})
    page = (await b.http.get(r.headers["location"])).text if r.status_code == 303 else r.text
    assert TWIN in _plain(page)
    for call in (
        lambda: svc.create_list(SUB, name),
        lambda: svc.rename_list(SUB, "Trades", name),
        lambda: svc.move_to_list(SUB, ["w1"], name),
        lambda: svc.set_alerts(SUB, "w1", 10, None, None, list_name=name),
    ):
        with pytest.raises(DeckError, match="differ only in capitals"):
            call()
    assert [x["name"] for x in svc.lists(SUB)] == ["Trades", "Wants"]
    assert _row(stack)["list_name"] == "" and _row(stack)["alert_pct"] is None


async def test_n73_two_such_lists_of_before_keep_working_and_can_be_renamed(b, stack: Stack) -> None:
    svc = stack.gw.prices
    _cards(stack, ("w1", "Sol Ring"))
    svc.create_list(SUB, "Wants")
    with stack.gw.db.tx() as c:
        c.execute("INSERT INTO watch_lists (sub, name, created_at) VALUES (?, 'wants', 1)", (SUB,))
    assert svc.move_to_list(SUB, ["w1"], "wants", picked=True) == 1
    assert svc.rename_list(SUB, "wants", "Later") == "Later"
    assert svc.rename_list(SUB, "Wants", "WANTS") == "WANTS"
    assert [x["name"] for x in svc.lists(SUB)] == ["Later", "WANTS"]


async def test_n73_an_undo_makes_no_second_list_either(b, stack: Stack) -> None:
    svc = stack.gw.prices
    _cards(stack, ("w1", "Sol Ring"), list="wants")
    with stack.gw.db.tx() as c:
        c.execute("INSERT OR IGNORE INTO watch_lists (sub, name, created_at) VALUES (?, 'wants', 1)", (SUB,))
    svc.create_list(SUB, "B")
    page = await _hub(b, "w:w1", "list", list="B")
    assert _row(stack)["list_name"] == "B"
    with stack.gw.db.tx() as c:
        c.execute("DELETE FROM watch_lists WHERE sub = ? AND name = 'wants'", (SUB,))
    svc.create_list(SUB, "Wants")
    assert "Undone" in await _again(b, page)
    assert _row(stack)["list_name"] == "Wants"
    assert [x["name"] for x in svc.lists(SUB)] == ["B", "Wants"]


def test_n115_one_members_imports_push_out_only_their_own_oldest_file() -> None:
    files = LeftOutFiles()

    def read(who: str, link: str) -> str | None:
        return files.read(who, link.rsplit("/", 1)[1].removesuffix(".csv"))

    other = files.keep("two", "theirs")
    mine = [files.keep("one", str(n)) for n in range(6)]
    assert [read("one", link) for link in mine] == [None, "1", "2", "3", "4", "5"]
    assert read("two", other) == "theirs" and read("one", other) is None and read("one", "/x.csv") is None


SIGNS = ["=1+1", "+2 Mace", "-x", "@sum"]


@pytest.mark.parametrize("name", SIGNS)
def test_n116_no_cell_of_a_binder_file_starts_a_formula_and_the_import_reads_it_back(name: str) -> None:
    row = {"quantity": 2, "name": name, "set": "afr", "set_name": name, "tags": [name, "b"], "finish": "foil"}
    text = binder_csv([row])
    (cells,) = csv.DictReader(io.StringIO(text))
    assert (cells["Name"], cells["Tags"]) == ("'" + name, f"'{name},b")
    assert not [c for c in cells.values() if c[:1] in "=+-@" and c]
    (item,) = parse_collection_import(text)
    assert (item["name"], item["set"], item["finish"], item["quantity"]) == (name, "afr", "foil", 2)
    assert parse_export(text)[0].name == name


def test_n116_the_file_of_cards_left_out_has_the_same_guard() -> None:
    items = [{"name": n, "finish_given": n, "collector_number": n, "quantity": 1} for n in SIGNS * 6]
    text = left_out_csv(items, list(range(len(items))))
    rows = list(csv.DictReader(io.StringIO(text)))
    assert [r["Name"] for r in rows] == ["'" + n for n in SIGNS * 6]
    assert all(r["Finish"][0] == r["Collector Number"][0] == "'" for r in rows)
    back = parse_collection_import(text)
    assert [(i["name"], i["finish_given"], i["collector_number"]) for i in back] == [
        (n, n, n) for n in SIGNS * 6
    ]


@pytest.mark.parametrize("name", ["'=1", "''+a", "'-a"])
def test_n116_an_apostrophe_before_a_sign_comes_back_too(name: str) -> None:
    text = binder_csv([{"quantity": 1, "name": name, "set": "afr", "finish": "foil"}])
    (item,) = parse_collection_import(text)
    assert item["name"] == name


def test_n116_an_apostrophe_of_the_name_itself_stays() -> None:
    (item,) = parse_collection_import("Name\n'Til Death\n")
    assert item["name"] == "'Til Death"


def _names(page: Any) -> list[str]:
    return page.locator("#col-notes .notice .nt").all_inner_texts()


def test_e3_a_note_about_a_second_card_keeps_the_undo_of_the_first(site: Any) -> None:  # noqa: F811
    s, at = site
    seed_binder(s, 3)
    with at("/collection?view=list", 1280) as page:
        rows = page.locator("ul.colllist > li[data-id]")
        ids = [int(rows.nth(i).get_attribute("data-id")) for i in range(3)]
        names = [rows.nth(i).locator(".name").inner_text() for i in range(3)]
        kept = dict(s.ark.collections["alice"])
        for n, rid in enumerate(ids):
            _take_off(page, rid)
            page.locator(f"li[data-id='{rid}']").wait_for(state="detached")
            page.locator(".toast .msg", has_text=f"“{names[n]}” removed from your binder.").wait_for()
            page.wait_for_function(
                "n => document.querySelectorAll('#col-notes .notice button.btn').length === n", arg=n
            )
        notes = _names(page)
        assert [names[1] in notes[0], names[0] in notes[1]] == [True, True], notes
        held = len(s.ark.collections["alice"])
        page.locator("#col-notes .notice", has_text=names[0]).locator("button", has_text="Undo").click()
        page.locator(".toast .msg", has_text=f"“{names[0]}” is back").wait_for()
        assert len(s.ark.collections["alice"]) == held + 1
        page.wait_for_function(
            "() => document.querySelectorAll('#col-notes .notice button.btn').length === 2"
        )
        said = " ".join(_names(page))
        assert names[1] in said and names[2] in said and names[0] not in said
        for name in (names[1], names[2]):
            page.locator("#col-notes .notice", has_text=name).locator("button", has_text="Undo").click()
            page.locator(".toast .msg", has_text=f"“{name}” is back").wait_for()
        assert len(s.ark.collections["alice"]) == len(kept)
        assert page.locator("#col-notes .notice button.btn").count() == 0


def test_e3_a_note_that_a_card_is_back_goes_when_the_card_goes_again(site: Any) -> None:  # noqa: F811
    s, at = site
    seed_binder(s, 3)
    with at("/collection?view=list", 1280) as page:
        names = page.locator("ul.colllist > li[data-id] .name").all_inner_texts()

        def off(name: str) -> None:
            row = page.locator("ul.colllist > li[data-id]", has_text=name)
            _take_off(page, int(row.get_attribute("data-id")))
            page.locator(".toast .msg", has_text=f"“{name}” removed from your binder.").wait_for()

        for _round in range(3):
            off(names[0])
            page.locator(".toast button", has_text="Undo").click()
            page.locator(".toast .msg", has_text=f"“{names[0]}” is back").wait_for()
        off(names[1])
        page.locator("#col-notes .notice", has_text="is back").wait_for()
        off(names[0])
        page.locator("#col-notes .notice", has_text=names[1]).wait_for()
        said = _names(page)
        assert len(said) == 1 and "is back" not in said[0], said


def test_e3_an_undo_without_an_answer_keeps_its_button(site: Any) -> None:  # noqa: F811
    s, at = site
    seed_binder(s, 3)
    with at("/collection?view=list", 1280) as page:
        row = page.locator("ul.colllist > li[data-id]").first
        name, rid = row.locator(".name").inner_text(), int(row.get_attribute("data-id"))
        _take_off(page, rid)
        button = page.locator(".toast button", has_text="Undo")
        button.wait_for()
        held = len(s.ark.collections["alice"])
        page.route(
            "**/collection/api/**",
            lambda r: (page.wait_for_function("() => !document.querySelector('.toast')"), r.abort()),
        )
        page.evaluate(
            "() => { const b = document.querySelector('.toast button'); b.click();"
            " b.closest('.toast').remove(); }"
        )
        again = page.locator("#col-notes .notice", has_text=name).locator("button", has_text="Undo")
        again.wait_for(timeout=20000)
        page.unroute("**/collection/api/**")
        other = page.locator("ul.colllist > li[data-id]").first
        other.evaluate("(e, n) => { e.querySelector('input[name=name]').value = n; }", name)
        other.locator("button[value=inc]").click()
        settled(page)
        again.click()
        page.locator(".toast .msg", has_text=f"“{name}” is back").wait_for()
        assert len(s.ark.collections["alice"]) == held + 1


@pytest.mark.parametrize("first", ["lost", "refused"])
def test_e3_an_undo_refused_or_lost_again_stays_the_only_note(site: Any, first: str) -> None:  # noqa: F811
    s, at = site
    seed_binder(s, 3)
    busy = {"ok": False, "error": "unavailable", "message": "Archidekt can't be reached right now."}
    with at("/collection?view=list", 1280) as page:
        row = page.locator("ul.colllist > li[data-id]").first
        name, rid = row.locator(".name").inner_text(), int(row.get_attribute("data-id"))
        _take_off(page, rid)
        page.locator(".toast button", has_text="Undo").wait_for()
        held = len(s.ark.collections["alice"])
        answers = [first, "lost", "refused", "lost"]
        seen: list[str] = []

        def answer(route: Any) -> None:
            how = answers[min(len(seen), 3)]
            route.abort() if how == "lost" else route.fulfill(status=503, json=busy)

        page.route("**/collection/api/add**", answer)
        page.evaluate(
            "() => { const b = document.querySelector('.toast button'); b.click();"
            " b.closest('.toast').remove(); }"
        )
        notes = page.locator("#col-notes .notice", has_text=name)
        again = notes.locator("button:not([disabled])", has_text="Undo")
        for turn in range(4):
            again.wait_for(timeout=20000)
            assert notes.count() == 1, _names(page)
            other = page.locator("ul.colllist > li[data-id]").first
            other.evaluate("(e, n) => { e.querySelector('input[name=name]').value = n; }", name)
            other.locator("button[value=inc]").click()
            settled(page)
            assert again.count() == 1
            seen.append(answers[turn])
            if turn < 3:
                again.click()
        page.unroute("**/collection/api/add**")
        again.click()
        page.locator(".toast .msg", has_text=f"“{name}” is back").wait_for()
        assert len(s.ark.collections["alice"]) == held + 1 and notes.count() == 0


@pytest.mark.parametrize("how", ["lost", "refused"])
def test_e3_an_undo_that_fails_while_its_message_is_up_moves_to_a_note(site: Any, how: str) -> None:  # noqa: F811
    s, at = site
    seed_binder(s, 3)
    busy = {"ok": False, "error": "unavailable", "message": "Archidekt can't be reached right now."}
    with at("/collection?view=list", 1280) as page:
        row = page.locator("ul.colllist > li[data-id]").first
        name, rid = row.locator(".name").inner_text(), int(row.get_attribute("data-id"))
        held = len(s.ark.collections["alice"])
        _take_off(page, rid)
        page.route(
            "**/collection/api/add**",
            lambda r: r.abort() if how == "lost" else r.fulfill(status=503, json=busy),
        )
        page.locator(".toast button", has_text="Undo").click()
        note = page.locator("#col-notes .notice", has_text=name)
        note.locator("button:not([disabled])", has_text="Undo").wait_for(timeout=20000)
        assert note.count() == 1 and page.locator(".toast button", has_text="Undo").count() == 0
        page.unroute("**/collection/api/add**")
        note.locator("button", has_text="Undo").click()
        page.locator(".toast .msg", has_text=f"“{name}” is back").wait_for()
        assert len(s.ark.collections["alice"]) == held and note.count() == 0


def test_e3_failures_of_two_cards_stand_side_by_side_and_one_card_has_one(site: Any) -> None:  # noqa: F811
    s, at = site
    seed_binder(s, 3)
    with at("/collection?view=list", 1280) as page:
        rows = page.locator("ul.colllist > li[data-id]")
        names = [rows.nth(i).locator(".name").inner_text() for i in range(2)]
        page.route("**/collection/api/rows/**", lambda r: r.abort())
        for i in (0, 1, 1):
            rows.nth(i).locator("button[value=inc]").click()
            page.locator("#col-notes .notice.error", has_text=names[i]).wait_for()
            settled(page)
        notes = _names(page)
        assert len(notes) == 2 and names[1] in notes[0] and names[0] in notes[1], notes


@pytest.mark.parametrize("width", [360, 1280])
def test_e3_many_notes_scroll_inside_half_the_window(site: Any, width: int) -> None:  # noqa: F811
    s, at = site
    seed_binder(s, 3)
    with at("/collection?view=list", width, zoom=200) as page:
        page.route("**/collection/api/rows/**", lambda r: r.abort())
        rows = page.locator("ul.colllist > li[data-id]")
        names = [rows.nth(i).locator(".name").inner_text() for i in range(3)]
        for i, name in enumerate(names):
            rows.nth(i).locator("button[value=inc]").click()
            page.locator("#col-notes .notice.error", has_text=name).wait_for()
        redrawn(page)
        box = page.locator("#col-notes .own-notes")
        high, whole = box.evaluate("e => [e.clientHeight, e.scrollHeight]")
        assert high <= page.viewport_size["height"] / 2 + 1, (high, whole)
        last = page.locator("#col-notes .notice").last
        last.scroll_into_view_if_needed()
        assert names[0] in last.inner_text()
        assert page.evaluate("() => document.documentElement.scrollWidth - innerWidth") <= 0


def test_the_first_fact_of_a_tile_carries_no_mark_to_stay_together(site: Any) -> None:  # noqa: F811
    s, at = site
    seed_binder(s, 3)
    with at("/collection?view=grid", 360) as page:
        lines = page.locator("ul.collgrid .ty").evaluate_all("all => all.map(e => e.innerHTML)")
        assert lines and all("·" in line and not line.startswith("<span") for line in lines)
        assert page.locator("ul.collgrid .ty > .brk").count() >= len(lines)
