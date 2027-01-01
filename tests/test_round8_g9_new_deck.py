from __future__ import annotations

import html
import re

import pytest

from .conftest import Stack
from .test_companion import NAV, linked_browser


def _notice(page: str) -> str:
    found = re.search(r"<div class='notice[^>]*>(?:(?!</div>).)*From your scan(.*?)</div>", page, re.S)
    assert found, page[:400]
    return " ".join(re.sub(r"<[^>]+>", " ", html.unescape("From your scan" + found[1])).split())


@pytest.mark.parametrize("unmatched", [[], [("Blurred Name", 1)], [("Blurred Name", 3), ("Other", 1)]])
async def test_new_deck_from_a_scan_tells_the_cards_left_out(
    stack: Stack, unmatched: list[tuple[str, int]]
) -> None:
    b = await linked_browser(stack)
    card = {"name": "Sol Ring", "set": "c21", "collector_number": "263", "id": "a" * 8}
    items = [{"name": "Sol Ring", "quantity": 2, "status": "printing", "card": card}]
    items += [{"name": n, "quantity": q, "status": "not_found", "card": None} for n, q in unmatched]
    scan = stack.gw.scan.new_session("user-1", "Box one", items, source="web")["id"]
    try:
        page = (await b.http.get(f"/decks/new?scan_session={scan}", headers=NAV)).text
    finally:
        await b.aclose()
    told = _notice(page)
    if not unmatched:
        assert told == "From your scan “Box one”"
    elif len(unmatched) == 1:
        assert told == "From your scan “Box one”. 1 card was not matched and is left out: “Blurred Name”."
    else:
        said = "4 cards were not matched and are left out: “Blurred Name”, “Other”."
        assert told == f"From your scan “Box one”. {said}"
