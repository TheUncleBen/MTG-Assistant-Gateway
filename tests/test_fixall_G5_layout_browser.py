from __future__ import annotations

import os

import pytest

from . import test_kept_data_safe_browser as base
from .test_kept_data_safe_browser import _put
from .test_printing_picker_browser import _chromium, _page
from .ui_matrix import FOLD_UA
from .waits import open_page, resize

pytest.importorskip("playwright")

opened, server = base.opened, base.server
LONG = "Asmoranomardicadaistinaculdacar"
BIG = "() => { document.documentElement.style.fontSize = '32px'; dispatchEvent(new Event('resize')); }"


def _shot(page, name: str) -> None:
    if where := os.environ.get("MTG_SHOTS"):
        page.screenshot(path=f"{where}/{name}.png", full_page=True)


@pytest.fixture
def fold(server):
    from playwright.sync_api import sync_playwright

    _chromium()
    with sync_playwright() as p:
        browser, first, _ = _page(p, server, server.sign_in_and_link(), 673)
        ctx = browser.new_context(
            viewport={"width": 673, "height": 1000},
            has_touch=True,
            is_mobile=True,
            user_agent=FOLD_UA,
            storage_state=first.context.storage_state(),
        )
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        yield page
        assert errors == []
        browser.close()


@pytest.mark.parametrize("width", [600, 650, 673, 690, 720, 760, 800])
def test_the_number_of_copies_has_a_name_wherever_a_row_is_stacked(fold, server, width: int) -> None:
    page = fold
    _put(server)
    long = _put(server, 12, condition=2)
    server.ark.collections["alice"][long]["card"]["oracleCard"]["name"] = LONG
    server.ark.collections["alice"][long]["tags"] = [
        {"id": 1, "name": "landfall-and-ramp-synergies-with-an-extra-long-tag-name"},
        {"id": 2, "name": "trade binder page 12"},
    ]
    resize(page, {"width": width, "height": 900})
    open_page(page, f"{server.base}/collection?view=list")
    _shot(page, f"list-{width}")
    seen = page.evaluate(
        """() => {
          const list = document.querySelector('#cards'), th = list.querySelector('.tr.th');
          const head = th && getComputedStyle(th).display !== 'none' && th.getBoundingClientRect().height > 1;
          const under = (r) => {
            const t = r.querySelector('.thumbbtn').getBoundingClientRect();
            const n = r.querySelector('.tx .name').getBoundingClientRect();
            return n.top >= t.bottom - 1;
          };
          return [...list.querySelectorAll('.tr.row')].map((r) => {
            const cl = r.querySelector('.qc > .cl').getBoundingClientRect();
            return { head, named: cl.width > 8 && cl.height > 8, under: under(r) };
          });
        }"""
    )
    assert len(seen) == 2, seen
    for row in seen:
        assert row["head"] != row["named"] and not row["under"], (width, row)
