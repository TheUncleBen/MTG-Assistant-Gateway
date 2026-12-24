from __future__ import annotations

import html
import secrets

import pytest

from mtg_gateway import binder_library, prices

from .conftest import Stack, stack_with
from .test_watchlist import _browser, _options

stack_options = stack_with(_options())


def _ids(n: int) -> list[str]:
    return ["w_" + secrets.token_urlsafe(9) for _ in range(n)]


@pytest.mark.parametrize("n", [2500, 3000, prices.MAX_BULK])
async def test_as_many_cards_as_the_limit_says_can_be_changed(stack: Stack, n: int) -> None:
    b = await _browser(stack, link=True)
    try:
        data = {"action": "bulk", "do": "move", "new_list": "Trade", "watch_id": _ids(n)}
        r = await b.http.post("/watchlist", data={"csrf": await b.csrf("/watchlist"), **data})
        assert r.status_code == 303, r.text[:300]
    finally:
        await b.aclose()


@pytest.mark.parametrize("n", [prices.MAX_BULK + 1, 12_000])
async def test_more_than_the_limit_says_so(stack: Stack, n: int) -> None:
    b = await _browser(stack, link=True)
    try:
        data = {"action": "bulk", "do": "move", "new_list": "Trade", "watch_id": _ids(n)}
        r = await b.http.post("/watchlist", data={"csrf": await b.csrf("/watchlist"), **data})
        assert prices.TOO_MANY_PICKED in html.unescape(r.text) and "form expired" not in r.text
        assert r.status_code >= 400
    finally:
        await b.aclose()


@pytest.mark.parametrize("n", [prices.MAX_BULK + 1, 60_000])
async def test_the_binder_hub_does_not_change_the_first_5000_only(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, n: int
) -> None:
    b = await _browser(stack, link=True)
    try:
        csrf = await b.csrf("/binder")
        keys = _ids(n)
        rows = [{"key": k, "watch_id": k, "own": False} for k in keys]
        monkeypatch.setattr(binder_library, "all_rows", lambda *_: rows)
        r = await b.http.post("/binder", data={"csrf": csrf, "action": "alerts", "keys": " ".join(keys)})
        assert r.status_code == 303 and "err=1" in r.headers["location"], r.headers
        monkeypatch.undo()
        page = html.unescape((await b.http.get(r.headers["location"])).text)
        assert prices.TOO_MANY_PICKED in page
    finally:
        await b.aclose()
