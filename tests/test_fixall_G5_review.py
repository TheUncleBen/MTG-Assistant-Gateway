from __future__ import annotations

import re

import httpx
import pytest

from mtg_gateway import collection, prefs, theme

from . import test_fixall_G5_lists as lists
from .conftest import Stack
from .fake_archidekt import PRINTINGS
from .test_binder_prices import SUB, Clock
from .test_binder_release3 import _poll
from .test_binder_release3 import _seed as _seed_binder
from .test_browse_collection import NAV, linked
from .test_lists_page import WHO

member, stack_options, _watch, WANTS = lists.member, lists.stack_options, lists._watch, lists.WANTS


async def test_plus_in_two_tabs_says_the_count_it_did_not_know(member, stack: Stack) -> None:
    pin = stack.ark.account.pins[WHO][0]
    pin.update(quantity=4, notes="")
    csrf = await member.csrf(WANTS)
    data = {"csrf": csrf, "action": "edit", "pin_id": str(pin["id"]), "quantity": "4"}
    r = await member.http.post(
        "/lists/pins", data={**data, "seen": '{"quantity": 3}'}, headers={"Accept": "application/json"}
    )
    said = r.json()
    assert not said["ok"] and said["now"]["quantity"] == 4, said
    assert "changes nothing" not in said["message"] and "4" in said["message"], said
    assert pin["quantity"] == 4


async def test_not_in_a_list_takes_a_watched_card_out_of_its_list(member, stack: Stack) -> None:
    await _watch(member, name="Sol Ring", new_list="Mine")
    row = stack.gw.prices.find(SUB, "Sol Ring")[0]
    form = await lists._form(member, f"/watchlist?open={row['id']}", action="alerts")
    r = await member.http.post("/watchlist", data={**form, "list": ""})
    assert "ok=card_updated" in r.headers["location"]
    assert not stack.gw.prices.find(SUB, "Sol Ring")[0]["list_name"]
    await _watch(member, name="Sol Ring", list="Mine")
    await _watch(member, name="Sol Ring", list="")
    assert stack.gw.prices.find(SUB, "Sol Ring")[0]["list_name"] == "Mine"


async def test_watching_again_with_the_same_alert_keeps_the_card_on_the_defaults(
    member, stack: Stack
) -> None:
    prefs.save(stack.gw.db, SUB, prefs.WATCH_ALERTS, {"pct": 15.0})
    await _watch(member, name="Sol Ring")
    assert stack.gw.prices.find(SUB, "Sol Ring")[0]["uses_defaults"]
    _r, page = await _watch(member, name="Sol Ring", alert_pct="15")
    assert "You already watch this card." in page
    assert stack.gw.prices.find(SUB, "Sol Ring")[0]["uses_defaults"]
    _r, page = await _watch(member, name="Sol Ring", alert_pct="16")
    assert "Price alert saved." in page
    assert not stack.gw.prices.find(SUB, "Sol Ring")[0]["uses_defaults"]


async def test_a_heading_does_not_say_its_word_twice(member, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(theme, "WATCHLISTS", False)
    for path, word in ((WANTS, "pinned"), ("/lists/templates", "template")):
        page = (await member.http.get(path)).text
        head = re.search(r"<div class='list-head'><h2>(.*?)</h2>", page).group(1)
        assert lists._text(head).casefold().count(word) == 1, head


@pytest.fixture
def pictures(stack: Stack, monkeypatch: pytest.MonkeyPatch) -> None:
    Clock(monkeypatch)
    monkeypatch.setattr(collection, "IMPORT_PAUSE_POLL", 0.02)
    known = {p["id"]: {k: v for k, v in p.items() if k != "options"} for p in PRINTINGS}
    printing = stack.ark.printing
    monkeypatch.setattr(stack.ark, "printing", lambda pk: known.get(pk) or printing(pk))


async def test_cards_of_an_import_that_was_ended_have_their_picture(stack: Stack, pictures) -> None:
    b = await linked(stack)
    real = stack.ark.transport.handler
    try:
        _seed_binder(stack, 1)
        await b.http.get("/collection", headers=NAV)
        assert await stack.gw.prices.first_read(SUB)
        before = stack.gw.collection.binder.unfilled(SUB)
        csrf = await b.csrf("/collection")

        def handler(req: httpx.Request) -> httpx.Response:
            if "Grizzly" in str(req.url):
                return httpx.Response(503, json={"detail": "down"})
            return real(req)

        stack.ark.transport.handler = handler
        text = "1 Swamp (M21) 267\n1 Sol Ring (CMR) 472\n1 Grizzly Bears\n"
        r = await b.http.post("/collection", data={"csrf": csrf, "action": "import", "text": text})
        jid = r.headers["location"].split("=", 1)[1]
        await _poll(b, f"/collection/api/import/{jid}", ("failed",))
        stack.ark.transport.handler = real
        await b.http.post("/collection", data={"csrf": csrf, "action": "import_done", "job": jid})
        assert stack.gw.collection.binder.unfilled(SUB) == before
        assert len(stack.gw.collection.binder.listing(SUB)["rows"]) == 3
    finally:
        stack.ark.transport.handler = real
        await b.aclose()
