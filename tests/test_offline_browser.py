from __future__ import annotations

import httpx
import pytest

from mtg_gateway.app import create_app

from .conftest import OUTBOUND, make_settings
from .test_consent_browser import _chromium_or_skip, _launch
from .waits import open_page


def test_a_request_to_another_host_is_refused() -> None:
    with pytest.raises(httpx.ConnectError, match="tests stay offline"):
        httpx.get("https://api.scryfall.com/catalog/card-names")
    assert OUTBOUND.pop() == "https://api.scryfall.com/catalog/card-names"


async def test_the_catalog_download_at_start_up_uses_the_recorded_scryfall(tmp_path) -> None:
    scan = create_app(make_settings(tmp_path)).state.gateway.scan
    assert scan.scryfall.base == "https://scryfall.test"
    assert not await scan.names.load()
    await scan.scryfall.aclose()


def test_chromium_reaches_only_this_machine_and_routed_pages() -> None:
    from playwright.sync_api import Error, sync_playwright

    exe = _chromium_or_skip()
    with sync_playwright() as p:
        browser = _launch(p, exe)
        page = browser.new_page()
        with pytest.raises(Error, match="ERR_NAME_NOT_RESOLVED|ERR_PROXY_CONNECTION_FAILED"):
            open_page(
                page, "https://api.scryfall.invalid/cards/named?exact=Sol+Ring", timeout=10_000, idle=False
            )
        page.route("https://cards.scryfall.io/**", lambda r: r.fulfill(body=b"ok"))
        assert open_page(page, "https://cards.scryfall.io/x", idle=False).ok
        browser.close()
