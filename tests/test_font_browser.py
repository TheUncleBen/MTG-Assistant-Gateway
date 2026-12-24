from __future__ import annotations

import os
import re

import pytest

from .test_scan_browser import _chromium_path

pytest.importorskip("playwright")

SAMPLES = (
    ("10", "400 30.8px"),
    ("Archiveddecksnolongerplayedbutkeptforreference", "700 14px"),
)
WIDTHS = {
    "Lato": (35.75, 313.17),
    "Liberation Sans": (34.27, 336.11),
}
NAMED_RUN = "MTG_CHECK_FONT"
MEASURE = """([samples, family]) => samples.map(([text, font]) => {
  const el = document.createElement('span');
  el.textContent = text;
  el.style.cssText = 'position:absolute;white-space:nowrap;font:' + font + ' ' + family;
  document.body.append(el);
  return el.getBoundingClientRect().width;
})"""


def app_family() -> str:
    from mtg_gateway import theme

    found = re.search(r"min-width:320px;font-family:([^;}]+)", theme.CSS)
    assert found, "the page's own font list was not found in theme.py"
    return found.group(1)


def drawn(family: str) -> list[float]:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page.set_content("<!doctype html><body></body>")
        got = page.evaluate(MEASURE, [[list(s) for s in SAMPLES], family])
        browser.close()
    return got


def differs(got: list[float], font: str) -> list[str]:
    return [
        f'"{text}" at {size} is {width:.2f}px wide, {font} draws {want}px'
        for (text, size), width, want in zip(SAMPLES, got, WIDTHS[font], strict=True)
        if abs(width - want) > 0.2
    ]


def test_the_browser_draws_the_apps_first_font() -> None:
    family = app_family()
    first = family.split(",")[0].strip("\"' ")
    font = os.environ.get(NAMED_RUN, first)
    assert first in WIDTHS, f"the app's first font is now {first}: measure its widths and list them"
    assert font in WIDTHS, f"{NAMED_RUN}={font}: known fonts are {', '.join(WIDTHS)}"
    wrong = differs(drawn(family), font)
    assert not wrong, (
        f"This browser does not draw {font}, so every measured size here can differ from GitHub's. "
        "Install it (Ubuntu: fonts-lato, fonts-liberation), "
        f"or name a run in another font on purpose with {NAMED_RUN}. " + "; ".join(wrong)
    )


def test_the_font_check_sees_another_font() -> None:
    fallback = drawn("serif")
    for font in WIDTHS:
        assert len(differs(fallback, font)) == len(SAMPLES), (font, fallback)
