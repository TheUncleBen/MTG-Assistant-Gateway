from __future__ import annotations

import pytest

from .test_kept_scan_1_browser import QUIET_OCR, browser, scan_page  # noqa: F401
from .test_kept_scan_geometry_browser import gateway  # noqa: F401
from .test_scan_look_browser import opened  # noqa: F401
from .waits import settled


@pytest.mark.parametrize("width", [344, 360, 412])
@pytest.mark.parametrize("name", ["Sol Ring", "The Tabernacle at Pendrell Vale"])
def test_the_whole_added_message_shows_at_large_text(opened, width: int, name: str) -> None:  # noqa: F811
    page = opened(width=width, height=740, text=200)
    page.locator("#auto-switch").click()
    settled(page)
    page.evaluate(
        "(name) => document.dispatchEvent(new CustomEvent('scan:auto-added',"
        " {detail: {name, card: {set: 'cmr', collector_number: '472'}, foil: true, total: 12}}))",
        name,
    )
    settled(page)
    hidden = page.evaluate(
        """() => { const t = document.querySelector('#auto-toast .txt').getBoundingClientRect(), out = [];
        for (let y = t.top + 6; y < t.bottom; y += 8) {
          const at = document.elementFromPoint((t.left + t.right) / 2, y);
          if (!at || !at.closest('#auto-toast')) out.push(Math.round(y)); }
        return out; }"""
    )
    assert hidden == []
    page.locator("#auto-toast").wait_for(state="hidden", timeout=9_000)
    assert page.evaluate("() => getComputedStyle(document.querySelector('.controls')).position") == "sticky"
