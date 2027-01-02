from __future__ import annotations

import json

import pytest

from .conftest import COLLECTION, Stack, stack_with
from .test_decks_and_proxy import Browser, linked_user

stack_options = stack_with(COLLECTION)


@pytest.mark.parametrize("said", ["Not mine.", "Long. " * 4000, ""])
async def test_a_description_from_a_file_is_shown_before_the_deck_is_made(stack: Stack, said: str) -> None:
    await linked_user(stack)
    b = Browser(stack.h)
    await b.login()
    had = set(stack.ark.decks)
    text = {"cards": [{"name": "Opt", "quantity": 1}], **({"description": said} if said else {})}
    sent = {"name": "From a file", "format": "commander", "private": "1", "kind": "json"}
    sent |= {"source": json.dumps(text), "csrf": await b.csrf("/decks/new")}
    answer = await b.http.post("/decks/new", data=sent, follow_redirects=False)
    assert answer.status_code == 303, answer.text
    made, to = set(stack.ark.decks) - had, answer.headers["location"]
    if said:
        assert not made and to.startswith("/proposals/")
        words = "Not mine." if len(said) < 20_000 else "description is left out"
        assert words in (await b.http.get(to)).text
    else:
        assert made and to.startswith("/decks/")
    await b.http.aclose()
