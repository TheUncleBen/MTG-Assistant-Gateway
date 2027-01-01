from __future__ import annotations

import re
from typing import Any

import pytest

from . import fake_archidekt as FA
from .test_lost_answers_browser import EDIT, HOWS, SAVES, WAIT, Lost, _cut_once, lost, on_a_cable
from .waits import expect, open_page, settled

pytest.importorskip("playwright")

__all__ = ["lost"]

ADDED = "Added 1\u00a0× “Sol Talisman” to “Sample Commander Deck”."
REJECT = re.compile(r"/api/v1/proposals/[^/]+/reject$")


@pytest.fixture(autouse=True)
def talisman(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(FA.CARD_DB, "sol talisman", {"id": 9803, "oracleCard": {"name": "Sol Talisman"}})


def _add(lost: Lost, category: str = "") -> Any:
    page = lost.page
    open_page(page, f"{lost.server.base}/cards?q=sol", idle=False)
    page.locator("button[data-add='Sol Talisman']").first.click()
    page.locator("#ad-deck option[value='42']").wait_for(state="attached")
    for box, value in [("ad-deck", "42"), ("ad-cat", category)]:
        if value:
            page.locator(f"#{box} option[value='{value}']").wait_for(state="attached")
            page.locator(f"#{box}").evaluate(
                "(s, v) => { s.value = v; s.dispatchEvent(new Event('change', {bubbles: true})); }", value
            )
    page.locator(".addsheet.open button[type=submit]").click()
    return page.locator(".addsheet.open .msg")


def _toast(lost: Lost, text: str) -> Any:
    toast = lost.page.locator(".cards-toast:not(.busy-toast)")
    expect(toast.locator(".msg")).to_contain_text(text, timeout=WAIT)
    return toast


@pytest.mark.parametrize("how", HOWS)
def test_a_card_added_from_card_search_is_called_added_when_only_the_answer_got_lost(
    lost: Lost, how: str
) -> None:
    lost.lose(EDIT, how)
    _add(lost)
    toast = _toast(lost, ADDED)
    assert toast.locator("a", has_text="Open deck").get_attribute("href") == "/decks/42"
    expect(lost.page.locator(".addsheet.open")).to_have_count(0)
    assert lost.count("Sol Talisman") == 1


@pytest.mark.parametrize("how", HOWS)
def test_a_card_that_never_reached_the_gateway_can_be_added_again_and_lands_once(
    lost: Lost, how: str
) -> None:
    lost.lose(EDIT, how, keep_from_server=True)
    said = _add(lost)
    expect(said).to_have_text("The connection was lost; nothing was changed.", timeout=WAIT)
    assert lost.count("Sol Talisman") == 0
    lost.page.locator(".addsheet.open button[type=submit]").click()
    _toast(lost, ADDED)
    assert lost.count("Sol Talisman") == 1


def test_a_card_whose_fate_can_not_be_told_is_not_offered_again(lost: Lost) -> None:
    lost.lose(EDIT, "dropped")
    lost.page.route(SAVES, lambda r: r.abort("connectionreset"))
    _add(lost)
    toast = _toast(
        lost, "It is not known whether 1\u00a0× “Sol Talisman” was added to “Sample Commander Deck”."
    )
    assert "Open the deck to see." in toast.inner_text() and "nothing was changed" not in toast.inner_text()
    assert toast.locator("a", has_text="Open deck").count() == 1
    expect(lost.page.locator(".addsheet.open")).to_have_count(0)


@on_a_cable
def test_an_add_the_browser_repeats_on_a_cut_connection_lands_once(lost: Lost) -> None:
    cable = _cut_once(lost, b"/api/v1/decks/42/edit")
    _add(lost)
    _toast(lost, ADDED)
    assert cable.seen >= 2, "the browser did not repeat the request, so this test shows nothing"
    assert lost.count("Sol Talisman") == 1


def test_a_confirmed_add_that_never_arrived_takes_its_proposal_back(lost: Lost) -> None:
    said = _add(lost, "Commander")
    yes = lost.page.locator(".mtgbox .acts button", has_text="Save anyway")
    yes.wait_for()
    settled(lost.page)
    lost.lose(EDIT, "dropped", keep_from_server=True)
    with lost.page.expect_response(REJECT, timeout=WAIT) as back:
        yes.click()
    assert back.value.status == 200
    expect(said).to_have_text("The connection was lost; nothing was changed.")
    assert lost.count("Sol Talisman") == 0


def test_an_add_without_a_connection_says_at_once_that_it_is_not_known(lost: Lost) -> None:
    page = lost.page
    open_page(page, f"{lost.server.base}/cards?q=sol", idle=False)
    page.locator("button[data-add='Sol Talisman']").first.click()
    page.locator("#ad-cat option").nth(1).wait_for(state="attached")
    page.context.set_offline(True)
    page.locator(".addsheet.open button[type=submit]").click()
    expect(page.locator(".addsheet.open .msg")).to_have_text(
        "No connection; it is not known whether the change was made."
    )
    page.context.set_offline(False)
    assert lost.count("Sol Talisman") == 0
