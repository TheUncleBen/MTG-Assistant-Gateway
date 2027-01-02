from __future__ import annotations

from urllib.parse import parse_qs

import pytest

from mtg_gateway import ui, waiting_strip

from .test_overflow_sweep_browser import server
from .test_round8_g9_look_browser import show
from .waits import poll, settled, still

pytest.importorskip("playwright")

__all__ = ["server", "show"]

TICK = """() => { const c = [...document.querySelectorAll('input[type=checkbox][form], [name=pick]')]
  .filter(e => /sel|deck_id|watch_id|pick/.test(e.name)).slice(0, 2);
  c.forEach(e => e.click()); if (c[0]) c[0].focus(); return c.length; }"""


def _watch(page) -> list[dict[str, list[str]]]:
    sent: list[dict[str, list[str]]] = []

    def hold(route) -> None:
        if route.request.method == "POST":
            sent.append(parse_qs(route.request.post_data or "", keep_blank_values=True))
            route.abort()
        else:
            route.continue_()

    page.route("**/*", hold)
    return sent


def _chosen(show, path: str):
    page = show(path, "laptop")
    sent = _watch(page)
    pick = page.get_by_role("button", name="Select", exact=True)
    if pick.count() and pick.first.is_visible():
        pick.first.click()
    still(page)
    assert page.evaluate(TICK) >= 1
    return page, sent


@pytest.mark.parametrize(
    ("path", "box", "keys", "does", "field"),
    [
        ("/decks", "decks-bulk-move", ["ArrowDown"], "move", "folder_id"),
        ("/decks", "decks-bulk-vis", ["ArrowDown"], "visibility", "visibility"),
        ("/collection", "col-bulk-tags", ["Space"], "tags", "tags"),
        ("/watchlist", "w-alerts", ["3"], "alerts", None),
    ],
)
def test_enter_in_a_box_for_several_items_does_what_this_box_says(
    show, path: str, box: str, keys: list[str], does: str, field: str | None
) -> None:
    page, sent = _chosen(show, path)
    opener = f".ui-bar [data-box-open={box}]"
    assert page.locator(opener).count(), page.evaluate(
        "() => [...document.querySelectorAll('.ui-bar [data-box-open]')].map(e => e.dataset.boxOpen)"
    )
    page.evaluate("q => document.querySelector(q).click()", opener)
    settled(page)
    still(page)
    page.locator(f"#{box} input:visible").first.focus()
    for key in keys:
        page.keyboard.press(key)
    chosen = page.evaluate("() => document.activeElement.value")
    page.keyboard.press("Enter")
    poll(page, lambda: bool(sent))
    assert [s["do"] for s in sent] == [[does]], sent
    if field:
        assert sent[0][field] == [chosen], sent


@pytest.mark.parametrize("scripts", [True, False])
@pytest.mark.parametrize("path", ["/decks", "/collection", "/watchlist", "/proposals"])
def test_enter_on_a_ticked_row_sends_nothing(show, path: str, scripts: bool) -> None:
    page = show(path, "laptop")
    if not scripts:
        page.context.route("**/*.js*", lambda r: r.abort())
        page.reload(wait_until="domcontentloaded")
    sent = _watch(page)
    pick = page.get_by_role("button", name="Select", exact=True)
    if scripts and pick.count() and pick.first.is_visible():
        pick.first.click()
    still(page)
    assert page.evaluate(TICK) >= 1
    page.keyboard.press("Enter")
    page.wait_for_timeout(400)
    assert sent == []


def _bare(show, path: str):
    page = show(path, "laptop")
    page.context.route("**/*.js*", lambda r: r.abort())
    page.reload(wait_until="domcontentloaded")
    return page, _watch(page)


def _sent(page, sent) -> dict[str, list[str]]:
    poll(page, lambda: bool(sent))
    assert len(sent) == 1, sent
    return sent[0]


def test_enter_in_the_details_of_a_card_saves_them_without_scripts(show) -> None:
    page = show("/collection", "laptop")
    way = page.evaluate('() => document.querySelector(\'a[href*="details="], a[href*="edit="]\').href')
    page, sent = _bare(show, way.removeprefix(show.base))
    price = page.locator("#col-details [name=purchase_price]")
    price.fill("3.5")
    price.press("Enter")
    told = _sent(page, sent)
    assert told["action"] == ["details"] and told["purchase_price"] == ["3.5"]


@pytest.mark.parametrize("scripts", [True, False])
def test_enter_in_a_setting_saves_it_and_resets_no_other(show, scripts: bool) -> None:
    page = show("/admin/settings", "laptop")
    page.locator("[name=v_watch_max_cards]").fill("150")
    with page.expect_response(lambda r: r.request.method == "POST"):
        page.locator("form[action*=watchlists] button.primary").click()
    page = show("/admin/settings", "laptop")
    sent = _watch(page)
    if not scripts:
        page, sent = _bare(show, "/admin/settings")
    assert page.locator("form[action*=watchlists] button[name=reset]").count() == 1
    page.locator("[name=v_watch_max_decks]").fill("7")
    page.locator("[name=v_watch_max_decks]").press("Enter")
    told = _sent(page, sent)
    assert "reset" not in told and told["v_watch_max_decks"] == ["7"]


def test_enter_in_the_copy_box_copies_the_deck(show) -> None:
    page = show("/decks/42", "laptop")
    sent = _watch(page)
    page.evaluate("() => document.querySelector('[data-box-open=clone]').click()")
    page.locator("#clone input[name=name]").press("Enter")
    assert "name" in _sent(page, sent)


RISKY = """() => [...document.forms].flatMap(f => {
  const all = [...f.elements], first = all.find(e => e.type === 'submit');
  const typed = all.some(e => e.matches('input:not([type=hidden],[type=submit],[type=button],[type=file])'));
  if (!first || !typed || all.filter(e => e.type === 'submit').length < 2
    || !/reject|remove|delete|reset|stop|clear|undo/i.test(first.outerHTML)) return [];
  return [first.outerHTML.slice(0, 120)]; })"""


@pytest.mark.parametrize(
    "path", ["/collection", "/watchlist", "/decks", "/decks/42", "/proposals", "/admin/settings", "/account"]
)
def test_the_button_that_enter_presses_never_takes_anything_away(show, path: str) -> None:
    assert show(path, "laptop").evaluate(RISKY) == []


def test_the_waiting_strip_of_a_deck_starts_with_a_button_that_does_nothing() -> None:
    line = {"proposal_id": "p1", "summary": "Add 1 Opt", "version": 1, "created_at": 0}
    html = waiting_strip.deck_box_html([line], csrf="token", deck_id="42")
    assert html.split("<form", 1)[1].split("<button", 1)[1].startswith(ui.NO_ENTER.removeprefix("<button"))


@pytest.mark.parametrize("code", [229, 13])
def test_the_enter_that_ends_a_word_of_an_input_method_sends_nothing(show, code: int) -> None:
    page, sent = _chosen(show, "/decks")
    page.evaluate("() => document.querySelector('.ui-bar [data-box-open=decks-bulk-vis]').click()")
    settled(page)
    still(page)
    page.locator("#decks-bulk-vis input:visible").first.evaluate(
        "(e, c) => e.dispatchEvent(new KeyboardEvent('keydown',"
        " {key: 'Enter', keyCode: c, bubbles: true, cancelable: true}))",
        code,
    )
    if code == 13:
        poll(page, lambda: len(sent) == 1)
        return
    still(page)
    assert sent == []
