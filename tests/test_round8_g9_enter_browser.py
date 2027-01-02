from __future__ import annotations

from urllib.parse import parse_qs

import pytest

from .test_overflow_sweep_browser import server
from .test_round8_g9_look_browser import show
from .waits import settled, still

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
    for _ in range(200):
        if sent:
            break
        page.wait_for_timeout(20)
    assert [s["do"] for s in sent] == [[does]], sent
    if field:
        assert sent[0][field] == [chosen], sent


@pytest.mark.parametrize("scripts", [True, False])
@pytest.mark.parametrize("path", ["/decks", "/collection", "/watchlist", "/proposals"])
def test_enter_on_a_ticked_row_sends_nothing(show, path: str, scripts: bool) -> None:
    page = show(path, "laptop")
    if not scripts:
        page.context.route("**/*.js*", lambda r: r.abort())
        page.reload()
    sent = _watch(page)
    pick = page.get_by_role("button", name="Select", exact=True)
    if scripts and pick.count() and pick.first.is_visible():
        pick.first.click()
    still(page)
    assert page.evaluate(TICK) >= 1
    page.keyboard.press("Enter")
    page.wait_for_timeout(400)
    assert sent == []
