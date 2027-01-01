from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from .test_collection_page_browser import _seed
from .test_kept_cardview_browser import browser
from .test_printing_picker_browser import Server
from .waits import expect, frame, open_page, poll, reload_page, sized

pytest.importorskip("playwright")

__all__ = ["browser"]

ROWS = "#cards > li[data-id]"
SUB = "user-1"


@pytest.fixture
def server(tmp_path: Path) -> Iterator[Server]:
    s = Server(tmp_path)
    s.app.state.gateway.scan.names.set_names(["Sol Ring"])
    s.start()
    try:
        yield s
    finally:
        s.stop()


@pytest.fixture
def binder(browser, server: Server) -> Iterator:
    made = []
    sid = server.sign_in_and_link()

    def make(n: int, query: str = "?view=list", *, width: int = 1280, clock: bool = False, script: str = ""):
        _seed(server, n)
        ctx = browser.new_context(viewport={"width": width, "height": 900})
        made.append(ctx)
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        ctx.route("https://cards.scryfall.io/**", lambda r: r.fulfill(status=404))
        if script:
            ctx.add_init_script(script)
        page = ctx.new_page()
        if clock:
            page.clock.install()
        open_page(page, f"{server.base}/collection{query}")
        return page

    try:
        yield make
    finally:
        for ctx in made:
            ctx.close()


def _remove(page) -> None:
    page.locator(ROWS).first.locator("form.qty button[value=dec]").click()


def test_the_words_and_the_button_of_a_binder_notice_stay_beside_the_close_button(binder) -> None:
    page = binder(1, width=360)
    page.route(
        "**/collection/api/rows/*", lambda r: r.fulfill(status=401, json={"ok": False, "error": "signed_out"})
    )
    _remove(page)
    strip = page.locator("#col-notes .notice[data-strip]")
    action = strip.locator("a, button:not(.nx)")
    expect(action).to_have_count(1)
    close = strip.locator(".nx").bounding_box()
    words = strip.locator(".nt").bounding_box()
    button = action.bounding_box()
    assert words["y"] < close["y"] + close["height"], (words, close)
    beside = words["x"] >= close["x"] + close["width"] or words["x"] + words["width"] <= close["x"]
    assert beside, (words, close)
    assert button["x"] >= words["x"] and button["x"] + button["width"] <= words["x"] + words["width"] + 1


def test_a_notice_that_is_to_be_remembered_stays_closed_on_the_next_visit(binder) -> None:
    page = binder(1, "?view=list&sort=price")
    note = page.locator("#col-notes .notice[data-remember]")
    expect(note).to_have_count(1)
    note.locator("[data-dismiss]").click()
    reload_page(page)
    expect(page.locator(ROWS)).to_have_count(1)
    expect(note).to_have_count(0)


@pytest.mark.parametrize("call", ["setItem", "getItem"], ids=["saving-fails", "reading-fails"])
def test_without_browser_storage_the_notice_still_closes_and_the_page_still_works(binder, call: str) -> None:
    broken = (
        f"const real = Storage.prototype.{call};"
        f" Storage.prototype.{call} = function (k, ...rest) {{"
        " if (String(k).startsWith('mtg.binder.closed.')) throw new Error('no storage');"
        " return real.call(this, k, ...rest); };"
    )
    page = binder(1, "?view=list&sort=price", script=broken)
    expect(page.locator(".collection .col-select")).to_be_visible()
    note = page.locator("#col-notes .notice[data-remember]")
    note.locator("[data-dismiss]").click()
    expect(note).to_have_count(0)


def test_a_removal_with_no_connection_says_so_and_gives_the_row_its_buttons_back(binder) -> None:
    page = binder(1)
    page.context.set_offline(True)
    _remove(page)
    expect(page.locator("#col-notes .notice.error")).to_have_text(
        re.compile("No connection; it is not known whether .+ was changed[.]")
    )
    expect(page.locator(ROWS).first.locator("form.qty button[value=dec]")).to_be_enabled()


def test_one_entry_left_is_never_called_all_1(binder) -> None:
    page = binder(2)
    line = page.locator(".loadmore p")
    expect(line).to_have_text("All 2 entries shown.")
    _remove(page)
    expect(line).to_have_text("1 entry shown.")


def test_the_undo_of_a_removal_is_offered_for_15_seconds(binder) -> None:
    page = binder(2, clock=True)
    undo = page.locator(".toast button", has_text="Undo")
    _remove(page)
    expect(undo).to_be_visible()
    page.clock.run_for(13_000)
    expect(undo).to_be_visible()
    page.clock.run_for(3_000)
    expect(undo).to_have_count(0)


def test_undo_puts_the_row_back_with_its_copies_printing_finish_condition_and_language(
    binder, server: Server
) -> None:
    page = binder(0)
    ark = server.ark
    ark.next_coll_id += 1
    body = {"quantity": 1, "modifier": "Foil", "condition": 3, "language": 7}
    row = ark._collection_row(ark.next_coll_id, ark.printing(124027), body)
    ark.collections.setdefault("alice", {})[row["id"]] = row
    reload_page(page)
    before = dict(row)
    _remove(page)
    undo = page.locator(".toast button", has_text="Undo")
    with page.expect_response("**/collection/api/add") as added:
        undo.click()
    assert added.value.ok
    (back,) = ark.collections["alice"].values()
    kept = ("quantity", "modifier", "condition", "language")
    assert {k: back[k] for k in kept} == {k: before[k] for k in kept}
    assert back["card"]["collectorNumber"] == "1075"


def test_picking_the_default_sort_again_is_sent_and_remembered(binder, server: Server) -> None:
    page = binder(3)
    server.db.set_pref(SUB, "sort.collection", {"sort": "name", "dir": "desc"})
    with page.expect_response("**/collection/api/rows?**") as got:
        page.locator("#col-q").press_sequentially("o")
    asked = parse_qs(urlsplit(got.value.url).query)
    assert asked["sort"] == ["added"], asked
    assert server.db.get_pref(SUB, "sort.collection")["sort"] == "added"


def test_select_all_ticks_only_the_cards_the_name_box_leaves_showing(binder) -> None:
    page = binder(10)
    held: list = []
    page.route("**/collection/api/rows?**", lambda r: held.append(r))
    page.locator("#col-q").fill("sol")
    frame(page)
    showing = page.locator(f"{ROWS}:visible").count()
    total = page.locator(ROWS).count()
    assert 0 < showing < total, (showing, total)
    page.locator(".collection .col-select").click()
    page.locator(".collection .col-all").click()
    ticked = page.evaluate(
        "() => [...document.querySelectorAll('#cards .chk input[name=sel]:checked')]"
        ".map(b => b.closest('li').hidden)"
    )
    assert ticked == [False] * showing, ticked
    poll(page, lambda: bool(held))
    for route in held:
        route.abort()


def test_no_cards_match_is_not_said_while_cards_are_still_to_be_loaded(binder) -> None:
    page = binder(30)
    held: list = []
    page.route("**/collection**", lambda r: held.append(r))
    assert page.locator(".loadmore [data-load-more]").count() == 1
    page.locator("#col-q").fill("zzzz")
    expect(page.locator(ROWS).first).to_be_hidden()
    frame(page)
    assert page.locator(".col-nomatch").is_hidden()


def test_the_frame_beside_a_binder_notices_words_stays_the_same_at_large_text(binder) -> None:
    page = binder(1, width=360)
    beside = """() => {
      const at = document.getElementById('col-notes');
      at.innerHTML = "<div class='notice'><button class='nx'></button>"
        + "<span style='flex:1'>Words</span></div>";
      const strip = at.firstChild.getBoundingClientRect();
      const words = at.querySelector('span').getBoundingClientRect();
      return strip.width - words.width;
    }"""
    usual = page.evaluate(beside)
    page.evaluate(sized("document.documentElement.style.setProperty('font-size', '28px', 'important')"))
    assert page.evaluate(beside) == pytest.approx(usual, abs=1)
