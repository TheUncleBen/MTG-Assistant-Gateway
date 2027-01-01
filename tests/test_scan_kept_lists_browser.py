from __future__ import annotations

import re
from typing import Any

import pytest

from .test_scan_lost_cards_browser import OWNER, Scan, _to_binder, scan, shared  # noqa: F401
from .waits import reload_page

DRAFT = "() => 'mtg-scan-draft-v1:' + JSON.parse(document.querySelector('#scan-config').text).draft"
LISTS = DRAFT.replace("draft-v1", "list-v1") + " + ':'"
FILL = """(room) => {
  let text = '', step = 1 << 20;
  while (step >= 64) {
    try { localStorage.setItem('fill', text + 'x'.repeat(step)); text += 'x'.repeat(step); }
    catch (e) { step >>= 1; }
  }
  localStorage.setItem('fill', text.slice(room));
}"""
SLOW = """(ms) => {
  const send = window.fetch;
  window.fetch = (to, how) => String(to).includes('/scan/api/resolve')
    ? new Promise((r) => setTimeout(r, ms)).then(() => send(to, how)) : send(to, how);
}"""
TWO = [[2, "Sol Ring", "c21", ""], [1, "Cultivate", "msc", ""]]


def _again(scan: Scan) -> Any:  # noqa: F811
    context = scan.page.context
    scan.page.close()
    scan.page = scan.open(context.new_page())
    return scan.page


def _copy(scan: Scan) -> Any:  # noqa: F811
    held = scan.page.evaluate(
        "() => Object.entries(sessionStorage).filter(([k]) => k.startsWith('mtg-scan-tab'))"
    )
    copy = scan.page.context.new_page()
    copy.add_init_script(
        f"for (const [k, v] of {held!r}) if (!sessionStorage[k]) sessionStorage.setItem(k, v);"
    )
    return scan.open(copy)


def _row(scan: Scan, copies: int, ident: str = "") -> dict[str, Any]:  # noqa: F811
    card = scan.card("Sol Ring", "c21")
    if ident:
        card = {**card, "scryfall_id": ident}
    return {"quantity": copies, "name": "Sol Ring", "card": card, "status": "printing"}


def _put(scan: Scan, key: str, rows: list[dict[str, Any]]) -> None:  # noqa: F811
    draft = {"items": rows, "sessionId": None, "sessionName": "", "dirty": True}
    scan.page.evaluate("([k, v]) => localStorage.setItem(k, JSON.stringify(v))", [key, draft])


def _open_saved(scan: Scan, name: str) -> None:  # noqa: F811
    scan.tab("Sessions")
    scan.page.locator("ul.sessions a", has_text=name).click()


def _named(scan: Scan, name: str) -> None:  # noqa: F811
    scan.tab("List")
    scan.page.locator("#session-name").fill(name)


def _items(scan: Scan) -> list[list[tuple[int, str]]]:  # noqa: F811
    ids = [s["id"] for s in scan.service.list_sessions(OWNER)]
    return sorted(
        [(i["quantity"], i["name"]) for i in scan.service.get_session(OWNER, sid)["items"]] for sid in ids
    )


def test_a_pasted_list_is_added_once_when_the_tab_is_changed_while_it_is_looked_up(
    scan: Scan,  # noqa: F811
) -> None:
    scan.page.evaluate(SLOW, 1200)
    scan.tab("Type")
    scan.page.locator("#paste-input").fill("2 Sol Ring (C21) 263\n1 Cultivate (MSC) 172")
    button = scan.page.get_by_role("button", name="Resolve list")
    button.click()
    scan.tab("List")
    scan.tab("Type")
    assert button.is_disabled()
    scan.page.locator("#type-result .notice", has_text="Added 2 lines").wait_for()
    assert scan.listed() == TWO and scan.pasted() == "" and button.is_enabled()


@pytest.mark.parametrize("end", ["\x0b", "\x0c", "\x85", "\u2028", "\x1e"])
def test_every_kind_of_line_end_leaves_nothing_behind(scan: Scan, end: str) -> None:  # noqa: F811
    scan.tab("Type")
    scan.page.evaluate(
        "(v) => { const t = document.querySelector('#paste-input'); t.value = v;"
        " t.dispatchEvent(new Event('input')); }",
        f"2 Sol Ring (C21) 263{end}1 Cultivate (MSC) 172",
    )
    scan.resolve()
    assert scan.listed() == TWO and scan.pasted() == ""


def test_a_pasted_list_is_not_added_to_a_scan_opened_meanwhile(scan: Scan) -> None:  # noqa: F811
    scan.store("Box A", "Cultivate", "msc", 2)
    scan.page.evaluate(SLOW, 2000)
    scan.tab("Type")
    scan.page.locator("#paste-input").fill("2 Sol Ring (C21) 263")
    with scan.page.expect_response(re.compile("/scan/api/resolve")):
        scan.page.get_by_role("button", name="Resolve list").click()
        _open_saved(scan, "Box A")
        scan.page.locator("#items li", has_text="Cultivate").wait_for()
        scan.tab("Type")
    scan.page.locator("#pasted-cards", has_text="nothing was added").wait_for()
    assert scan.listed() == [[2, "Cultivate", "msc", ""]] and scan.pasted() == "2 Sol Ring (C21) 263"


@pytest.mark.parametrize("key", ["", "0123"])
def test_a_kept_list_survives_when_the_storage_is_almost_full(scan: Scan, key: str) -> None:  # noqa: F811
    base = scan.page.evaluate(LISTS if key else DRAFT)
    scan.page.evaluate("() => localStorage.clear()")
    _put(scan, base + key, [_row(scan, 1, f"x{i}") for i in range(300)])
    scan.page.evaluate(FILL, 100_000)
    _again(scan)
    assert len(scan.listed()) == 300
    scan.again()
    assert len(scan.listed()) == 300
    _again(scan)
    assert len(scan.listed()) == 300


def test_an_offered_list_survives_open_it_when_the_storage_is_almost_full(scan: Scan) -> None:  # noqa: F811
    base = scan.page.evaluate(LISTS)
    scan.add("Island", "fdn", 1)
    _put(scan, base + "0123", [_row(scan, 1, f"x{i}") for i in range(300)])
    scan.page.evaluate(FILL, 100_000)
    scan.again()
    scan.page.locator("#other-lists").get_by_role("button", name="Open it").click(timeout=60_000)
    scan.page.wait_for_function("() => window.__scan.state.items.length === 300", timeout=60_000)
    scan.page.locator("#other-lists", has_text="1 card").wait_for(timeout=60_000)
    scan.again()
    assert len(scan.listed()) == 300


def test_the_list_of_an_open_tab_of_the_version_before_is_left_alone(scan: Scan) -> None:  # noqa: F811
    _put(scan, scan.page.evaluate(DRAFT), [_row(scan, 40)])
    scan.add("Island", "fdn", 1)
    scan.page.evaluate("() => { window.__scan.setSetLock('cmr'); window.__scan.setFoilDefault(true); }")
    page = _again(scan)
    page.locator("#other-lists", has_text="40 cards").wait_for()
    assert scan.listed() == [[1, "Island", "fdn", ""]]
    assert page.evaluate("() => [window.__scan.getSetLock(), window.__scan.getFoilDefault()]") == [
        "cmr",
        True,
    ]


def test_a_copy_of_a_tab_never_puts_back_an_older_list(scan: Scan) -> None:  # noqa: F811
    scan.add("Sol Ring", "c21", 20)
    copy = _copy(scan)
    scan.add("Island", "fdn", 5)
    scan.add("Cultivate", "msc", 1, page=copy)
    copy.wait_for_timeout(2600)
    scan.again()
    reload_page(copy)
    copy.wait_for_function("() => window.__scan")
    assert scan.listed() == [[20, "Sol Ring", "c21", ""], [5, "Island", "fdn", ""]]
    assert scan.listed(copy) == [[20, "Sol Ring", "c21", ""], [1, "Cultivate", "msc", ""]]


def test_a_page_that_comes_back_does_not_write_its_old_list_over_a_newer_one(scan: Scan) -> None:  # noqa: F811
    scan.add("Sol Ring", "c21", 20)
    scan.page.wait_for_function(
        "() => Object.keys(localStorage).some((k) => /^mtg-scan-list-v1:/.test(k)"
        " && JSON.parse(localStorage[k]).items.length === 1)"
    )
    scan.page.evaluate(
        """() => { const k = Object.keys(localStorage).find((x) => /^mtg-scan-list-v1:/.test(x));
        const d = JSON.parse(localStorage[k]); d.items[0].quantity = 25; localStorage[k] = JSON.stringify(d);
        window.old = true; dispatchEvent(new PageTransitionEvent('pageshow', {persisted: true})); }"""
    )
    scan.page.wait_for_function("() => !window.old && window.__scan")
    assert scan.listed() == [[25, "Sol Ring", "c21", ""]]


def test_undo_of_a_removed_card_leaves_another_scan_alone(scan: Scan) -> None:  # noqa: F811
    scan.store("Box A", "Cultivate", "msc", 2)
    scan.add("Sol Ring", "c21", 3)
    scan.add("Island", "fdn", 1)
    scan.tab("List")
    scan.page.locator("#items .kebab").first.click()
    scan.page.get_by_role("menuitem", name="Remove").click()
    scan.save()
    _open_saved(scan, "Box A")
    scan.page.locator("#items li", has_text="Cultivate").wait_for()
    scan.page.get_by_role("button", name="Undo").last.click()
    scan.page.get_by_text("Another list is open now, so Sol Ring was not put back.").wait_for()
    assert scan.listed() == [[2, "Cultivate", "msc", ""]]


def test_a_scan_deleted_after_its_answer_was_lost_is_stored_once_again(scan: Scan) -> None:  # noqa: F811
    scan.add("Sol Ring", "c21", 3)
    _named(scan, "Trade pile")
    scan.lose_answers(3)
    assert "not known" in scan.save()
    scan.tab("Sessions")
    scan.page.locator("ul.sessions .btn-outline-danger").click()
    scan.page.locator(".mtgbox").get_by_role("button", name="Delete", exact=True).click()
    scan.page.get_by_text("No saved scans yet").wait_for()
    scan.tab("List")
    for _ in range(2):
        assert scan.save().startswith("Saved as")
        assert "saved as Trade pile" in scan.page.locator("#summary").inner_text()
        assert scan.stored() == [("Trade pile", 3)]


@pytest.mark.parametrize("times", [1, 3])
def test_undo_of_save_to_binder_after_a_lost_delete_brings_the_scan_back(scan: Scan, times: int) -> None:  # noqa: F811
    scan.add("Sol Ring", "c21", 3)
    _named(scan, "Trade pile")
    scan.save()
    left = [times]

    def lose(route: Any) -> None:
        if route.request.method != "DELETE" or not left[0]:
            route.continue_()
            return
        left[0] -= 1
        route.fetch()
        route.abort("connectionreset")

    scan.page.route(re.compile("/scan/api/sessions/scan_"), lose)
    _to_binder(scan)
    assert scan.stored() == []
    scan.page.locator("#list-msg").get_by_role("button", name="Undo").click()
    scan.page.locator("#list-msg", has_text="The saved scan is back too.").wait_for()
    assert scan.stored() == [("Trade pile", 3)]


@pytest.mark.parametrize("press", ["save", "binder"])
def test_two_tabs_with_one_saved_scan_lose_nothing(scan: Scan, press: str) -> None:  # noqa: F811
    scan.add("Sol Ring", "c21", 3)
    _named(scan, "Trade pile")
    scan.save()
    copy = _copy(scan)
    copy.get_by_role("button", name="Copy it here").click()
    scan.add("Island", "fdn", 5)
    scan.tab("List")
    scan.save()
    first, scan.page = scan.page, copy
    if press == "save":
        scan.add("Cultivate", "msc", 1)
        scan.tab("List")
        assert "changed in another place" in scan.save()
        assert _items(scan) == [[(3, "Sol Ring"), (1, "Cultivate")], [(3, "Sol Ring"), (5, "Island")]]
        assert not scan.save().startswith("The saved scan was changed") and len(_items(scan)) == 2
    else:
        scan.tab("List")
        assert "The saved scan was kept." in _to_binder(scan)
        assert _items(scan) == [[(3, "Sol Ring"), (5, "Island")]]
    first.close()


def _unanswered(scan: Scan, method: str, arrives: bool = True) -> None:  # noqa: F811
    left = [3]

    def lose(route: Any) -> None:
        if route.request.method != method or not left[0]:
            route.continue_()
            return
        left[0] -= 1
        if arrives:
            route.fetch()
        route.abort("connectionreset")

    scan.page.route(re.compile("/scan/api/sessions/scan_"), lose)


@pytest.mark.parametrize("press", ["Delete it", "Open it"])
def test_an_old_offer_never_takes_the_list_of_an_open_tab(scan: Scan, press: str) -> None:  # noqa: F811
    context = scan.page.context
    scan.page.evaluate("() => localStorage.clear()")
    other = scan.open(context.new_page())
    scan.add("Island", "fdn", 1)
    _put(scan, scan.page.evaluate(LISTS) + "0123", [_row(scan, 20)])
    scan.again()
    reload_page(other)
    other.wait_for_function("() => window.__scan")
    other.evaluate("() => { window.addEventListener('storage', (e) => e.stopImmediatePropagation(), true); }")
    stale = other.locator("#other-lists").get_by_role("button", name=press)
    stale.wait_for()
    scan.page.locator("#other-lists").get_by_role("button", name="Open it").click()
    scan.page.wait_for_function("() => window.__scan.state.items[0].quantity === 20")
    scan.add("Cultivate", "msc", 2)
    if stale.count():
        stale.evaluate("(b) => b.click()")
        sure = other.locator(".mtgbox").get_by_role("button", name="Delete", exact=True)
        if press == "Delete it" and sure.count():
            sure.click()
        other.wait_for_timeout(500)
    other.locator("#other-lists", has_text="20 cards").wait_for(state="detached")
    assert not any(row[0] == 20 for row in scan.listed(other))
    scan.again()
    assert scan.listed() == [[20, "Sol Ring", "c21", ""], [2, "Cultivate", "msc", ""]]


def test_save_again_after_a_lost_answer_keeps_what_another_tab_added(scan: Scan) -> None:  # noqa: F811
    scan.add("Sol Ring", "c21", 3)
    _named(scan, "Pile")
    scan.lose_answers(3)
    assert "not known" in scan.save()
    sid = scan.service.list_sessions(OWNER)[0]["id"]
    more = {**_row(scan, 5), "name": "Island", "card": scan.card("Island", "fdn")}
    scan.service.update_session(OWNER, sid, items=[_row(scan, 3), more])
    assert "changed in another place" in scan.save()
    assert _items(scan) == [[(3, "Sol Ring")], [(3, "Sol Ring"), (5, "Island")]]


@pytest.mark.parametrize("again", ["save", "binder"])
def test_a_lost_answer_and_one_more_card_stay_one_scan(scan: Scan, again: str) -> None:  # noqa: F811
    scan.add("Sol Ring", "c21", 3)
    _named(scan, "Pile")
    scan.save()
    scan.add("Island", "fdn", 5)
    scan.tab("List")
    _unanswered(scan, "PUT")
    assert "not known" in scan.save()
    scan.again()
    scan.page.unroute_all()
    scan.add("Cultivate", "msc", 1)
    scan.tab("List")
    if again == "save":
        assert scan.save().startswith("Saved as Pile")
        assert _items(scan) == [[(3, "Sol Ring"), (5, "Island"), (1, "Cultivate")]]
    else:
        assert "kept" not in _to_binder(scan)
        assert _items(scan) == []


def test_a_delete_that_never_arrived_is_not_taken_for_done(scan: Scan) -> None:  # noqa: F811
    scan.add("Sol Ring", "c21", 3)
    _named(scan, "Pile")
    scan.save()
    _unanswered(scan, "DELETE", arrives=False)
    assert "The saved scan was kept." in _to_binder(scan)
    _open_saved(scan, "Pile")
    scan.page.locator("#items li").first.wait_for()
    scan.add("Island", "fdn", 5)
    scan.tab("List")
    for _ in range(2):
        assert scan.save().startswith("Saved as Pile")
        assert _items(scan) == [[(3, "Sol Ring"), (5, "Island")]]


@pytest.mark.parametrize("wrote", [True, False])
def test_a_copy_that_outlives_the_first_tab_keeps_its_newest_list(scan: Scan, wrote: bool) -> None:  # noqa: F811
    scan.add("Sol Ring", "c21", 20)
    copy = _copy(scan)
    if wrote:
        scan.add("Cultivate", "msc", 1, page=copy)
    scan.add("Island", "fdn", 5)
    scan.page.close()
    scan.page = copy
    newest = [[20, "Sol Ring", "c21", ""], [5, "Island", "fdn", ""]]
    if wrote:
        copy.locator("#other-lists", has_text="25 cards").wait_for()
        assert scan.listed() == [[20, "Sol Ring", "c21", ""], [1, "Cultivate", "msc", ""]]
        copy.locator("#other-lists").get_by_role("button", name="Open it").click()
    copy.wait_for_function("() => window.__scan.state.items.some((i) => i.name === 'Island')")
    assert scan.listed() == newest
    scan.again()
    assert scan.listed() == newest


def test_a_list_the_browser_can_not_keep_says_so_until_it_is_saved(scan: Scan) -> None:  # noqa: F811
    note = scan.page.locator("#not-kept")
    scan.add("Sol Ring", "c21", 3)
    assert note.count() == 0
    scan.page.evaluate(FILL, 0)
    scan.page.evaluate("() => { try { for (;;) localStorage.fill += 'x'; } catch (e) { return; } }")
    for name, set_code in (("Island", "fdn"), ("Cultivate", "msc")):
        scan.add(name, set_code, 5)
        note.wait_for()
        assert note.count() == 1 and "gone when you close the page" in note.inner_text()
    scan.tab("List")
    scan.save()
    note.wait_for(state="detached")
    scan.add("Island", "fdn", 1)
    note.wait_for()
    scan.page.evaluate("() => localStorage.removeItem('fill')")
    scan.add("Island", "fdn", 1)
    note.wait_for(state="detached")
    before = scan.listed()
    scan.again()
    assert scan.listed() == before and note.count() == 0
