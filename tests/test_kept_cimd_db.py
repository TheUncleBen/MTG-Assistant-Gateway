from __future__ import annotations

import asyncio
import gc

import pytest

from mtg_gateway import cimd
from mtg_gateway.cimd import CimdError, CimdFetcher, is_cimd_client_id

from .conftest import Stack, StackOptions, stack_with
from .test_assistant_modes import CLAUDE_CB, browser, connect, linked_member, set_app_mode
from .test_decks_and_proxy import call, structured
from .test_kept_auth_provider_archidekt import _cards_page
from .test_parity_hand_actions import _form, linked

stack_options = stack_with(StackOptions(settings={"writes_enabled": True}, scryfall=True))


@pytest.mark.parametrize(
    ("query", "opened"), [("?q=opt", False), ("?x=is%3Afetchland", True), ("?o=draw", True)]
)
async def test_more_filters_opens_with_the_page_when_a_field_in_it_is_used(
    stack: Stack, query: str, opened: bool
) -> None:
    page = await _cards_page(stack, query)
    tag = page[page.index("<details class='cs-more'") :]
    assert (" open" in tag[: tag.index(">")]) is opened


def test_a_host_with_non_ascii_text_is_never_taken_as_a_metadata_client() -> None:
    assert is_cimd_client_id("https://[2001:db8::1%25a]/c.json") is True
    assert is_cimd_client_id("https://[2001:db8::1%é]/c.json") is False


async def test_a_lookup_that_fails_after_its_caller_gave_up_is_not_logged_as_unretrieved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cimd, "DNS_TIMEOUT", 0.01)
    let_fail = asyncio.Event()
    finished = asyncio.Event()

    async def resolve(host: str) -> list[str]:
        try:
            await let_fail.wait()
            raise OSError("late failure")
        finally:
            finished.set()

    loop = asyncio.get_running_loop()
    logged: list[dict] = []
    before = loop.get_exception_handler()
    loop.set_exception_handler(lambda _loop, context: logged.append(context))
    fetcher = CimdFetcher(resolver=resolve)
    try:
        with pytest.raises(CimdError, match="timed out"):
            await fetcher.fetch("https://client.example/c.json", known=True)
        let_fail.set()
        await finished.wait()
        for _ in range(5):
            await asyncio.sleep(0)
        gc.collect()
        assert [c["message"] for c in logged] == []
    finally:
        loop.set_exception_handler(before)
        await fetcher.aclose()


async def test_an_administrators_disconnect_keeps_the_mode_the_member_chose(stack: Stack) -> None:
    h = stack.h
    await linked_member(stack)
    await connect(h, CLAUDE_CB, "Claude")
    b = await browser(h)
    assert (await set_app_mode(b, "claude", "semi")).status_code == 303
    await b.aclose()
    assert h.db.revoke_all_for_user("user-1")["tokens"]
    again, _ = await connect(h, CLAUDE_CB, "Claude")
    assert structured(await call(h, again, "account_status"))["approval_mode"] == "semi"


class _NeverForgets(dict):
    def __delitem__(self, key: object) -> None:
        pass


async def test_a_deck_archidekt_still_serves_after_a_delete_is_reported_not_trusted(stack: Stack) -> None:
    b = await linked(stack)
    try:
        stack.ark.decks = _NeverForgets(stack.ark.decks)
        r = await _form(b, "/decks/42/delete", {"name": "Sample Commander Deck"})
        assert stack.ark.deleted == [42]
        assert r.status_code != 303 and "can still be read" in r.text, r.text
    finally:
        await b.aclose()
