from __future__ import annotations

import pytest

from .test_scan_look_browser import browser, gateway, opened  # noqa: F401
from .waits import settled

pytest.importorskip("playwright")


@pytest.mark.parametrize(
    "width,height,text",
    [(600, 900, 100), (600, 900, 200), (720, 900, 200), (1280, 800, 100), (1280, 800, 200)],
)
def test_photo_and_the_shutter_are_in_view(opened, width: int, height: int, text: int) -> None:  # noqa: F811
    page = opened(width=width, height=height, text=text, init="")
    settled(page)
    whole = """() => [...document.querySelectorAll('.controls .ctl, #shutter')].filter((e) => e.offsetHeight)
      .map((e) => { const r = e.getBoundingClientRect(), x = (r.left + r.right) / 2;
      return [r.top + 4, r.bottom - 4].every((y) => e.contains(document.elementFromPoint(x, y))); })"""
    assert page.evaluate("() => window.scrollY") == 0
    assert page.evaluate(whole) == [True, True]
    page.evaluate("() => window.scrollTo(0, document.documentElement.scrollHeight)")
    settled(page)
    low, top = page.evaluate(
        "() => [document.querySelector('#camera').getBoundingClientRect().bottom,"
        " document.querySelector('.controls').getBoundingClientRect().top]"
    )
    assert low <= top
