from __future__ import annotations

import io
import operator
import re
from collections.abc import Callable, Iterator
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from mtg_gateway import custom_pictures
from mtg_gateway.archidekt import ArchidektError

from . import test_kept_binder_hub_browser as hub
from .test_collection_page_browser import _seed as seed_binder
from .test_kept_binder_hub_browser import chromium  # noqa: F401
from .waits import back_page, poll

pytest.importorskip("playwright")


@pytest.fixture
def site(chromium: Any, tmp_path: Path) -> Iterator[tuple[Any, Callable[..., Any]]]:  # noqa: F811
    s = hub.build(tmp_path)
    with hub.serving(s):
        yield s, hub.opener(chromium, s, hub.sign_in(s))


def _watch(s: Any, n: int) -> None:
    with s.db.tx() as c:
        for i in range(n):
            c.execute(
                "INSERT INTO watch_cards (id, sub, name, set_code, collector_number, finish, scryfall_id, "
                "created_at) VALUES (?, 'user-1', ?, 'cmm', ?, 'nonfoil', ?, ?)",
                (f"w{i}", f"Card {i:03}", str(i), f"id-{i}", i),
            )


def _custom(i: int, name: str, picture: str = "") -> dict[str, Any]:
    keys = ("Name", "ManaCost", "Types", "SubTypes", "SuperTypes", "Text", "Power", "Toughness", "Loyalty")
    front = {f"front{k}": "" for k in (*keys, "ArtistName", "ImageUrl")}
    return {
        "id": i,
        "owner": 77,
        **front,
        "frontName": name,
        "frontTypes": "Creature",
        "frontImageUrl": picture,
        "hasBack": False,
        "setCode": "",
        "collectorNumber": "",
    }


def _png() -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (300, 420), "red").save(out, "PNG")
    return out.getvalue()


def _losing(lose: list[bool]) -> Callable[[Any], None]:
    def cut(route: Any) -> None:
        if lose:
            lose.pop()
            route.fetch()
            route.abort()
        else:
            route.continue_()

    return cut


@pytest.fixture
def pictures(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fetch(_url: str, _http: Any = None) -> tuple[bytes, str]:
        return _png(), "image/png"

    monkeypatch.setattr(custom_pictures, "fetch", fetch)


def _edit(page: Any, name: str) -> None:
    row = page.locator(".lp .ui-table .tr[data-row]", has_text=name).first
    row.locator(".kebab").click()
    page.locator(".ctxmenu [role=menuitem]", has_text="Edit").first.click()
    page.locator("#cc-box").wait_for()


def _frame(page: Any) -> str:
    return re.sub(r"\s+", " ", page.locator("#cc-box .lp-crop[data-crop='f']").inner_text()).strip()


def _choose(page: Any, data: bytes) -> None:
    with page.expect_file_chooser() as chooser:
        page.locator("#cc-box .lp-pick:visible").first.click()
    chooser.value.set_files({"name": "a.png", "mimeType": "image/png", "buffer": data})


def test_r38_no_tick_stays_behind_after_stop_watching_and_back(site: Any) -> None:
    s, at = site
    _watch(s, 5)
    with at("/watchlist", 1280) as page:
        ticks = page.locator(".watch-page .w-t .chk input[name=watch_id]")
        ticks.nth(1).check()
        with page.expect_navigation():
            page.locator(".watch-page .ui-bar [data-box-open=w-stop]").first.click()
        assert ticks.count() == 4
        back_page(page)
        ticked = page.locator(".watch-page .w-t .chk input[name=watch_id]:checked").count()
        assert ticked == 0 or page.locator(".watch-page .ui-bar").is_visible()
        with s.db._lock:
            left = s.db._conn.execute("SELECT count(*) FROM watch_cards").fetchone()[0]
        assert left == 4 and ticked == (1 if ticks.count() == 5 else 0)


def test_r39_a_file_that_cannot_be_read_leaves_the_saved_picture(site: Any, pictures: None) -> None:
    s, at = site
    s.ark.account.customs["alice"] = [_custom(1, "Aaa Card", "https://storage.example.com/uploads/1.png")]
    with at("/lists/custom", 1280) as page:
        _edit(page, "Aaa")
        assert _frame(page) == "Picture set"
        _choose(page, b"not a picture")
        page.locator(".toast", has_text="could not be read").wait_for()
        assert _frame(page) == "Picture set"
        _choose(page, _png())
        page.locator("#cc-box .lp-cropper").wait_for()
        with page.expect_file_chooser():
            page.locator("#cc-box .lp-cropper button", has_text="Choose another").click()
        assert _frame(page) == "Picture set"


def test_r40_a_late_picture_answer_marks_only_its_own_card(site: Any, pictures: None) -> None:
    s, at = site
    s.ark.account.customs["alice"] = [
        _custom(1, "Aaa Card", "https://storage.example.com/uploads/1.png"),
        _custom(2, "Bbb Card"),
    ]
    with at("/lists/custom", 1280) as page:
        held: list[Any] = []
        page.route("**/lists/custom/picture", lambda r: held.append(r))
        _edit(page, "Aaa")
        _choose(page, _png())
        page.locator("#cc-box .lp-cropper button", has_text="Use this").click()
        poll(page, lambda: held)
        page.locator("#cc-box .bx").click()
        page.locator("#cc-box").wait_for(state="hidden")
        _edit(page, "Bbb")
        assert _frame(page) == "No picture yet"
        held[0].fulfill(json={"ok": True, "message": "Picture saved."})
        page.locator(".toast", has_text="Picture saved").wait_for()
        assert _frame(page) == "No picture yet"


def test_r40_a_late_picture_answer_leaves_a_new_crop_of_the_same_card(site: Any, pictures: None) -> None:
    s, at = site
    s.ark.account.customs["alice"] = [_custom(1, "Aaa Card")]
    with at("/lists/custom", 1280) as page:
        held: list[Any] = []
        page.route("**/lists/custom/picture", lambda r: held.append(r))
        _edit(page, "Aaa")
        _choose(page, _png())
        page.locator("#cc-box .lp-cropper button", has_text="Use this").click()
        poll(page, lambda: held)
        page.locator("#cc-box .bx").click()
        page.locator("#cc-box").wait_for(state="hidden")
        _edit(page, "Aaa")
        _choose(page, _png())
        page.locator("#cc-box .lp-cropper").wait_for()
        held[0].fulfill(json={"ok": True, "message": "Picture saved."})
        page.locator(".toast", has_text="Picture saved").wait_for()
        assert page.locator("#cc-box .lp-cropper").is_visible()


def test_r42_the_first_visit_reads_the_binder_and_says_so(site: Any) -> None:
    s, at = site
    seed_binder(s, 5)
    prices = s.app.state.gateway.prices
    real, calls, go = prices.read_binder, [], []

    async def slow(sub: str) -> Any:
        import asyncio

        calls.append(sub)
        while not go:
            await asyncio.sleep(0.05)
        return await real(sub)

    prices.read_binder = slow
    with at("/lists", 1280) as page:
        page.goto(f"{s.base}/binder?show=all", wait_until="domcontentloaded")
        text = page.inner_text("main")
        assert "Your binder is being read" in text and "Nothing here yet" not in text
        assert page.locator(".bn-seg .cn").all_inner_texts()[:2] == ["…", "…"]
        assert "0 cards" not in text
        go.append(True)
        page.locator(".bn-rows .bn-row").first.wait_for(timeout=15000)
        assert page.locator(".bn-rows .bn-row").count() == 5 and calls == ["user-1"]
        assert "being read" not in page.inner_text("main")


def test_r42_a_binder_that_cannot_be_read_says_so(site: Any) -> None:
    s, at = site

    async def broken(_sub: str) -> Any:
        raise RuntimeError("down")

    s.app.state.gateway.prices.read_binder = broken
    with at("/binder?show=all", 390) as page:
        said = page.locator(".notice", has_text="could not be read from Archidekt")
        said.wait_for(timeout=15000)
        assert said.is_visible() and said.locator("a", has_text="Try again").is_visible()
        assert "Nothing here yet" not in page.inner_text("main")


def test_r42_try_again_reads_once(site: Any) -> None:
    s, at = site
    calls: list[str] = []

    async def broken(sub: str) -> Any:
        calls.append(sub)
        raise RuntimeError("down")

    s.app.state.gateway.prices.read_binder = broken
    with at("/binder?show=all", 1280) as page:
        again = page.locator(".notice a", has_text="Try again")
        again.wait_for(timeout=15000)
        before = len(calls)
        again.click()
        again.wait_for(timeout=15000)
        page.wait_for_timeout(4000)
        assert again.is_visible() and len(calls) == before + 1


def test_r43_select_all_takes_the_rows_that_were_not_loaded_yet(site: Any) -> None:
    s, at = site
    _watch(s, 130)
    with at("/binder?show=want", 1280) as page:
        poll(page, lambda: not page.locator(".bn-reading").count() and page.locator(".bn-row").count() == 60)
        page.locator(".bn-select").click()
        page.locator(".ui-bar details.bar-more summary").click()
        page.locator("[data-bulk=all]").click()
        page.locator(".ui-bar .count", has_text="130").wait_for(timeout=10000)
        assert page.locator(".bn-tick:checked").count() == 130
        assert page.locator(".bn-more").count() == 0


@pytest.mark.parametrize("again", [1, 3])
def test_r255_an_undo_after_an_undo_whose_answer_was_lost_puts_the_card_back(site: Any, again: int) -> None:
    s, at = site
    seed_binder(s, 1)
    (row,) = s.ark.collections["alice"].values()
    row["quantity"] = 1

    def held() -> list[int]:
        return [r["quantity"] for r in s.ark.collections["alice"].values()]

    with at("/collection", 1280) as page:
        for _ in range(again):
            lose = [True] * 3
            page.route("**/collection/api/add", _losing(lose))
            page.locator("form.qty button[value=dec]").first.click()
            poll(page, lambda: held() == [])
            page.locator(".toast button", has_text="Undo").click()
            poll(page, lambda: held() == [1])
            page.locator("form.qty button[value=dec]").first.wait_for(timeout=15000)
            poll(page, partial(operator.not_, lose), timeout=15000)
            page.unroute("**/collection/api/add")
            page.locator("form.qty button[value=dec]").first.click()
            poll(page, lambda: held() == [])
            page.locator(".toast button", has_text="Undo").last.click()
            poll(page, lambda: held() == [1])
            assert "One of your presses" not in page.inner_text("main")


def test_undo_after_a_search_for_another_card_leaves_the_found_list_as_it_is(site: Any) -> None:
    s, at = site
    seed_binder(s, 3)
    for row in s.ark.collections["alice"].values():
        row["quantity"] = 1
    with at("/collection?view=list", 1280) as page:
        rows = page.locator("ul.colllist > li[data-id]")
        first = rows.first.locator("input[name=name]").first.input_value()
        other = next(
            n
            for n in (rows.nth(i).locator("input[name=name]").first.input_value() for i in range(3))
            if n != first
        )
        rows.first.locator("form.qty button[value=dec]").click()
        undo = page.locator(".toast button", has_text="Undo")
        undo.wait_for()
        page.locator("#col-q").fill(other)
        poll(page, lambda: rows.count() == 1 and page.locator("[aria-busy=true]").count() == 0)
        undo.click()
        page.locator(".toast .msg", has_text=f"“{first}” is back in your binder.").wait_for()
        poll(page, lambda: page.locator("[aria-busy=true]").count() == 0)
        assert rows.count() == 1 and rows.first.locator("input[name=name]").first.input_value() == other
        assert page.locator("#col-count").inner_text().startswith("1 entry")
        assert len(s.ark.collections["alice"]) == 3


@pytest.mark.parametrize("removed", [True, False])
@pytest.mark.parametrize("by", ["minus", "remove"])
def test_a_delete_whose_answer_was_lost_has_an_undo_that_looks_first(
    site: Any, monkeypatch: pytest.MonkeyPatch, by: str, removed: bool
) -> None:
    s, at = site
    seed_binder(s, 3)
    first = next(iter(s.ark.collections["alice"].values()))
    first["quantity"], first["purchasePrice"] = 1, 2.5
    client = s.app.state.gateway.collection.client
    real = client.collection_delete

    async def lost(token: str, ids: list[int]) -> None:
        if removed:
            await real(token, ids)
        s.ark.fail_collection_reads = True
        raise ArchidektError("unavailable", "no answer")

    monkeypatch.setattr(client, "collection_delete", lost)
    with at("/collection?view=list", 1280) as page:
        rows = page.locator("ul.colllist > li[data-id]")
        row = page.locator(f"ul.colllist > li[data-id='{first['id']}']")
        if by == "minus":
            row.locator("form.qty button[value=dec]").click()
        else:
            row.locator(".kebab").click()
            page.locator(".ctxmenu [role=menuitem]", has_text="Remove").first.click()
        note = page.locator("#col-notes .notice[data-strip]")
        note.locator("button", has_text="Undo").wait_for(timeout=15000)
        assert "Undo looks first and puts it back only if it is gone." in note.inner_text()
        s.ark.fail_collection_reads = False
        note.locator("button", has_text="Undo").click()
        said = "is back in your binder" if removed else "never left your binder, so nothing was put back"
        page.locator(".toast, #col-notes", has_text=said).first.wait_for(timeout=15000)
        poll(page, lambda: page.locator("[aria-busy=true]").count() == 0 and rows.count() == 3)
        held = [r for r in s.ark.collections["alice"].values() if r["card"]["id"] == first["card"]["id"]]
        assert len(s.ark.collections["alice"]) == 3
        assert [(r["quantity"], r["purchasePrice"]) for r in held] == [(1, 2.5)]


@pytest.fixture
def unsure(site: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    s, at = site
    seed_binder(s, 3)
    first = next(iter(s.ark.collections["alice"].values()))
    first["quantity"], first["purchasePrice"] = 3, 2.5
    client = s.app.state.gateway.collection.client
    real = client.collection_delete
    way = {"removed": True, "down": True}

    async def lost(token: str, ids: list[int]) -> None:
        if not way["down"] or way["removed"]:
            await real(token, ids)
        if way["down"]:
            s.ark.fail_collection_reads = True
            raise ArchidektError("unavailable", "no answer")

    monkeypatch.setattr(client, "collection_delete", lost)
    return s, at, first, way


def _take_off(page: Any, rid: int) -> None:
    page.locator(f"ul.colllist > li[data-id='{rid}'] .kebab").click()
    page.locator(".ctxmenu [role=menuitem]", has_text="Remove").first.click()


def _held(s: Any, like: dict[str, Any]) -> list[tuple[int, Any]]:
    rows = s.ark.collections["alice"].values()
    return [(r["quantity"], r["purchasePrice"]) for r in rows if r["card"]["id"] == like["card"]["id"]]


@pytest.mark.parametrize("how", ["down", "lost"])
def test_an_undo_that_fails_once_can_be_pressed_again(unsure: Any, how: str) -> None:
    s, at, first, _way = unsure
    with at("/collection?view=list", 1280) as page:
        _take_off(page, first["id"])
        undo = page.locator("#col-notes .notice[data-strip] button", has_text="Undo")
        undo.wait_for(timeout=15000)
        if how == "lost":
            s.ark.fail_collection_reads = False
            lose = [True] * 3
            page.route("**/collection/api/add", _losing(lose))
        undo.click()
        poll(page, lambda: undo.count() == 1 and undo.is_enabled(), timeout=15000)
        assert _held(s, first) == ([] if how == "down" else [(3, None)])
        s.ark.fail_collection_reads = False
        undo.click()
        page.locator(".toast", has_text="is back in your binder").first.wait_for(timeout=15000)
        poll(page, lambda: _held(s, first) == [(3, 2.5)])
        poll(page, lambda: undo.count() == 0)


def test_a_card_that_never_left_has_one_undo_after_it_is_removed_again(unsure: Any) -> None:
    s, at, first, way = unsure
    way["removed"] = False
    with at("/collection?view=list", 1280) as page:
        _take_off(page, first["id"])
        kept = page.locator("#col-notes .notice[data-strip] button", has_text="Undo")
        kept.wait_for(timeout=15000)
        _take_off(page, first["id"])
        page.locator("#col-notes .notice[data-strip]", has_text="was not changed").wait_for(timeout=15000)
        assert kept.count() == 1
        s.ark.fail_collection_reads = way["down"] = False
        _take_off(page, first["id"])
        page.locator(".toast", has_text="Removed").first.wait_for(timeout=15000)
        assert kept.count() == 0 and _held(s, first) == []
        page.locator(".toast button", has_text="Undo").click()
        poll(page, lambda: _held(s, first) == [(3, 2.5)])


def test_an_undo_that_may_have_landed_is_not_told_as_unchanged(unsure: Any) -> None:
    s, at, first, _way = unsure
    told = {
        "ok": False,
        "error": "unavailable",
        "may_have_changed": True,
        "message": "It may be back already.",
    }
    with at("/collection?view=list", 1280) as page:
        _take_off(page, first["id"])
        undo = page.locator("#col-notes .notice[data-strip] button", has_text="Undo")
        undo.wait_for(timeout=15000)
        s.ark.fail_collection_reads = False
        page.route(
            "**/collection/api/add",
            lambda route: route.fulfill(
                status=503, json=told, headers={"Content-Type": "application/json", "X-MTG-Answered": "again"}
            ),
        )
        undo.click()
        note = page.locator("#col-notes .notice[data-strip]", has_text="It may be back already.")
        note.wait_for(timeout=15000)
        assert "was not changed" not in note.inner_text() and undo.count() == 0


def test_each_lost_delete_keeps_its_own_undo(unsure: Any) -> None:
    s, at, first, way = unsure
    others = [r for r in s.ark.collections["alice"].values() if r["id"] != first["id"]]
    second, third = others[0], others[1]
    with at("/collection?view=list", 1280) as page:
        undo = page.locator("#col-notes .notice[data-strip] button", has_text="Undo")
        _take_off(page, first["id"])
        poll(page, lambda: undo.count() == 1, timeout=15000)
        s.ark.fail_collection_reads = False
        _take_off(page, second["id"])
        poll(page, lambda: undo.count() == 2, timeout=15000)
        page.locator(f"ul.colllist > li[data-id='{third['id']}'] button[value=inc]").click()
        page.locator("#col-notes .notice[data-strip]", has_text="was not changed").wait_for(timeout=15000)
        assert undo.count() == 2
        s.ark.fail_collection_reads = way["down"] = False
        for left in (1, 0):
            undo.first.click()
            poll(page, lambda n=left: undo.count() == n, timeout=15000)
        poll(page, lambda: len(_held(s, first)) == len(_held(s, second)) == 1)
        assert _held(s, first) == [(3, 2.5)]


def test_the_undo_of_a_second_lost_delete_has_the_newest_number(unsure: Any) -> None:
    s, at, first, way = unsure
    way["removed"] = False
    with at("/collection?view=list", 1280) as page:
        undo = page.locator("#col-notes .notice[data-strip] button", has_text="Undo")
        _take_off(page, first["id"])
        undo.wait_for(timeout=15000)
        s.ark.fail_collection_reads = False
        row = page.locator(f"ul.colllist > li[data-id='{first['id']}']")
        row.locator("button[value=inc]").click()
        poll(page, lambda: _held(s, first) == [(4, 2.5)] and undo.count() == 0)
        way["removed"] = True
        _take_off(page, first["id"])
        undo.wait_for(timeout=15000)
        s.ark.fail_collection_reads = False
        undo.click()
        poll(page, lambda: _held(s, first) == [(4, 2.5)])


def test_the_notice_of_a_lost_delete_names_its_printing(unsure: Any) -> None:
    _s, at, first, _way = unsure
    first["modifier"] = "Foil"
    with at("/collection?view=list", 1280) as page:
        line = page.locator(f"ul.colllist > li[data-id='{first['id']}']").get_attribute("data-setline")
        _take_off(page, first["id"])
        note = page.locator("#col-notes .notice[data-strip]")
        note.locator("button", has_text="Undo").wait_for(timeout=15000)
        name = first["card"]["oracleCard"]["name"]
        assert line and f"“{name}” ({line}, Foil): " in note.inner_text()


def test_r584_the_pressed_button_keeps_the_focus_while_copies_are_saved(site: Any) -> None:
    s, at = site
    s.ark.account.pins["alice"] = [
        {"id": 31, "card": s.ark.account._card(9003), "notes": "", "modifier": "Normal", "quantity": 1}
    ]
    with at("/collection/wants", 1280) as page:
        plus = page.locator(".lp-step button").last
        plus.focus()
        for copies in (2, 3):
            page.keyboard.press("Enter")
            poll(page, lambda n=copies: s.ark.account.pins["alice"][0]["quantity"] == n)
            poll(page, lambda: page.locator(".lp-step [aria-busy]").count() == 0 and plus.is_enabled())
            assert plus.evaluate("b => document.activeElement === b")


@pytest.mark.parametrize("path", ["/collection", "/lists/templates"])
def test_r88_after_back_the_list_follows_the_word_in_its_search(site: Any, path: str) -> None:
    s, at = site
    seed_binder(s, 5)
    s.ark.account.templates["alice"] = [
        {"id": n, "name": name, "includedInDeck": True, "includedInPrice": True, "isPremier": False}
        for n, name in enumerate(("Ramp", "Draw"), 1)
    ]
    rows = (
        "#listform ~ * [data-name], [data-name]" if path == "/collection" else ".lp .ui-table .tr[data-row]"
    )
    with at(path, 1280) as page:
        box = page.locator("#col-q, .lp .ui-tools input[type=search]").first
        all_rows = page.locator(rows).count()
        assert all_rows >= 2
        box.evaluate("(b) => { b.value = 'zzz'; }")
        page.evaluate("dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true }))")
        page.wait_for_function(
            "s => ![...document.querySelectorAll(s)].some(r => r.offsetHeight && !r.closest('.th'))", arg=rows
        )


def test_r478_the_move_box_names_the_card_in_quotes(site: Any) -> None:
    s, at = site
    _watch(s, 2)
    with at("/watchlist", 1280) as page:
        row = page.locator(".w-t .tr:not(.group)", has_text="Card 001").first
        row.locator(".kebab").click()
        page.locator(".ctxmenu [role=menuitem]", has_text="Move to list").first.click()
        page.locator(".mtgbox", has_text="Move “Card 001” to a list").wait_for()
