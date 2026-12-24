from __future__ import annotations

import sys
from collections.abc import Iterator
from contextlib import contextmanager

import pytest

from .test_scan_browser import _chromium_path

_LIVE: list = []
_ARGS = ["--no-sandbox", "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"]


class _Lent:
    def __init__(self, browser, made: list) -> None:
        self._browser = browser
        self._made = made
        self._own: list = []

    def new_context(self, **kw):
        ctx = self._browser.new_context(**kw)
        self._own.append(ctx)
        self._made.append(ctx)
        return ctx

    def new_page(self, **kw):
        return self.new_context(**kw).new_page()

    def close(self) -> None:
        for ctx in self._own:
            ctx.close()


class _Playwright:
    def __init__(self, browser) -> None:
        self._browser = browser
        self.made: list = []

    @property
    def chromium(self) -> _Playwright:
        return self

    def launch(self, **kw) -> _Lent:
        return _Lent(self._browser, self.made)


@pytest.fixture(scope="module", autouse=True)
def one_browser() -> Iterator[None]:
    from playwright.sync_api import sync_playwright

    real = _chromium_path
    exe = real()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    with pytest.MonkeyPatch.context() as mp, sync_playwright() as p:
        for module in list(sys.modules.values()):
            if getattr(module, "_chromium_path", None) is real:
                mp.setattr(module, "_chromium_path", lambda: exe)
        browser = p.chromium.launch(executable_path=exe, args=_ARGS)
        _LIVE.append(browser)
        try:
            yield
        finally:
            _LIVE.pop()
            browser.close()


@contextmanager
def borrowed() -> Iterator[_Playwright]:
    p = _Playwright(_LIVE[-1])
    try:
        yield p
    finally:
        for ctx in p.made:
            ctx.close()
