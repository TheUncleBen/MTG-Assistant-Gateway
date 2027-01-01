from __future__ import annotations

from collections.abc import Iterator

import pytest

from .kept_browser import borrowed, one_browser  # noqa: F401
from .test_cardsearch_browser import _chromium, _page
from .test_settings_page_browser import _admin
from .test_suggest_browser import Server
from .waits import back_page, open_page

pytest.importorskip("playwright")


@pytest.fixture
def server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Server]:
    s = Server(tmp_path_factory.mktemp("g7s"), admin_group="mtg-admins")
    s.start()
    yield s
    s.stop()


def test_after_back_the_settings_say_what_is_not_saved(server: Server) -> None:
    sid = _admin(server)
    with borrowed() as p:
        browser, page, errors = _page(p, server, sid, 1280, "light", _chromium())
        open_page(page, f"{server.base}/admin/settings")
        switch = "#s-row-update_check input[type=checkbox]"
        old = page.locator(switch).is_checked()
        page.locator("#s-row-update_check .track").click()
        said = page.get_by_text("1 change not saved yet")
        assert page.locator(switch).is_checked() != old and said.first.is_visible()
        open_page(page, f"{server.base}/admin")
        back_page(page)
        assert page.locator(switch).is_checked() != old
        said.first.wait_for(state="visible", timeout=5000)
        browser.close()
    assert errors == []
