from __future__ import annotations

import asyncio
import re
from typing import Any

import pytest

from mtg_gateway import reports_page

from .conftest import Stack, stack_with
from .test_companion import COMPANION, NAV, linked_browser
from .test_forge import BRACKETED, FakeForge

stack_options = stack_with(COMPANION)

LIST = "Commander\n1 Aesi, Tyrant of Gyre Strait\n\n// Lands\n99 Island\n"
PLACES = {
    "list": ("/reports", "/reports/test", {"decklist": LIST}, 1),
    "ab": ("/decks/42/compare?with=43", "/decks/42/compare/ab", {"with": "43"}, 1),
    "forge": ("/decks/42/compare?with=43", "/decks/42/compare/forge", {"with": "43"}, 2),
}


def _form(text: str, action: str) -> dict[str, str]:
    block = text.split(f"action='{action}'", 1)[1].split("</form>", 1)[0]
    return dict(re.findall(r"type='hidden' name='([^']+)' value='([^']*)'", block))


def _reports(stack: Stack) -> int:
    with stack.h.app.state.gateway.db.tx() as c:
        return int(c.execute("SELECT COUNT(*) FROM reports").fetchone()[0])


@pytest.mark.parametrize("together", [False, True])
@pytest.mark.parametrize("place", sorted(PLACES))
async def test_a_test_form_sent_twice_plays_once(stack: Stack, place: str, together: bool) -> None:
    page, action, fields, made = PLACES[place]
    reports: Any = stack.h.app.state.gateway.reports
    if place == "forge":
        reports.forge = FakeForge(brackets=BRACKETED).client()
    stack.ark.private.discard(43)
    b = await linked_browser(stack)
    try:
        sent = {**_form((await b.http.get(page, headers=NAV)).text, action), **fields}
        before = _reports(stack)
        if together:
            first, again = await asyncio.gather(*(b.http.post(action, data=sent) for _ in range(2)))
        else:
            first = await b.http.post(action, data=sent)
            await reports.settle()
            again = await b.http.post(action, data=sent)
        await reports.settle()
        assert first.status_code == again.status_code == 303, first.text + again.text
        assert first.headers["location"] == again.headers["location"]
        assert _reports(stack) == before + made
        fresh = {**_form((await b.http.get(page, headers=NAV)).text, action), **fields}
        third = await b.http.post(action, data=fresh)
        await reports.settle()
        if place == "forge":
            assert third.status_code == 409 and _reports(stack) == before + made
        else:
            assert third.status_code == 303 and _reports(stack) == before + 2 * made
    finally:
        await b.aclose()


@pytest.mark.parametrize("place", sorted(PLACES))
async def test_a_test_form_from_before_a_restart_starts_nothing_and_says_so(stack: Stack, place: str) -> None:
    page, action, fields, _made = PLACES[place]
    if place == "forge":
        stack.h.app.state.gateway.reports.forge = FakeForge(brackets=BRACKETED).client()
    stack.ark.private.discard(43)
    b = await linked_browser(stack)
    try:
        sent = {**_form((await b.http.get(page, headers=NAV)).text, action), **fields, "save_id": "0" * 24}
        before = _reports(stack)
        answer = await b.http.post(action, data=sent)
        assert answer.status_code == 409 and reports_page.STARTED_AGAIN in answer.text.replace("&#x27;", "'")
        assert _reports(stack) == before
    finally:
        await b.aclose()


async def test_a_refused_list_can_be_sent_again_from_the_same_form(stack: Stack) -> None:
    b = await linked_browser(stack)
    try:
        sent = _form((await b.http.get("/reports", headers=NAV)).text, "/reports/test")
        assert (await b.http.post("/reports/test", data={**sent, "decklist": " "})).status_code == 409
        assert (await b.http.post("/reports/test", data={**sent, "decklist": LIST})).status_code == 303
        await stack.h.app.state.gateway.reports.settle()
    finally:
        await b.aclose()
