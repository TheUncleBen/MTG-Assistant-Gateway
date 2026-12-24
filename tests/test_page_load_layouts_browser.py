from __future__ import annotations

import re

import pytest

from .test_editor_browser import PNG
from .test_layout_checks_browser import pages  # noqa: F401
from .test_overflow_sweep_browser import server  # noqa: F401
from .waits import open_page

pytest.importorskip("playwright")

MOST_LAYOUTS = 45
MORE_FOR_TEN_TIMES = 2
GRID = re.compile(r"(<ul class=['\"][^'\"]*collgrid[^'\"]*['\"][^>]*>)(.*?)(</ul>)", re.S)


def _layouts(first, times: int) -> int:
    base = first.url.split("/collection")[0]
    ctx = first.context.browser.new_context(
        viewport={"width": 360, "height": 800}, has_touch=True, is_mobile=True, service_workers="block"
    )
    ctx.add_cookies(first.context.cookies())
    picture = re.compile(r"https://cards\.scryfall\.io/.*")
    ctx.route(picture, lambda r: r.fulfill(status=200, content_type="image/png", body=PNG))

    def many(route) -> None:
        got = route.fetch()
        body, n = GRID.subn(lambda m: m.group(1) + m.group(2) * times + m.group(3), got.text())
        assert n == 1
        route.fulfill(response=got, body=body)

    if times > 1:
        ctx.route(base + "/collection", many)
    page = ctx.new_page()
    cdp = ctx.new_cdp_session(page)
    cdp.send("Performance.enable")
    open_page(page, base + "/collection", idle=False)
    page.wait_for_timeout(700)
    metrics = {m["name"]: m["value"] for m in cdp.send("Performance.getMetrics")["metrics"]}
    ctx.close()
    return int(metrics["LayoutCount"])


def test_the_phone_collection_page_loads_in_few_layouts(pages) -> None:  # noqa: F811
    first = pages("/collection", 360)
    runs = sorted(_layouts(first, 1) for _ in range(3))
    assert runs[1] <= MOST_LAYOUTS, runs


def test_layouts_on_load_do_not_grow_with_the_number_of_cards(pages) -> None:  # noqa: F811
    first = pages("/collection", 360)
    few = sorted(_layouts(first, 1) for _ in range(3))
    many = sorted(_layouts(first, 10) for _ in range(3))
    assert many[1] <= few[1] + MORE_FOR_TEN_TIMES, (few, many)
