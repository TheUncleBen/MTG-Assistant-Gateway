from __future__ import annotations

import ast
from pathlib import Path

import pytest

from .screen_changes import raw_changes, size_names
from .test_editor_browser import _link
from .test_overflow_sweep_browser import MEASURE
from .test_suggest_browser import Server, server  # noqa: F401
from .test_text_zoom_browser import TEXT_200
from .test_topbar_browser import chromium  # noqa: F401
from .waits import open_page, resize, sized, styled

pytest.importorskip("playwright")

HERE = Path(__file__).parent
SELF = {"waits.py", "screen_changes.py", Path(__file__).name}
LATE = """<style>#a{width:10px;height:1em}</style><p id=a>x</p><script>
  const a = document.getElementById('a');
  const step = n => requestAnimationFrame(() => { a.dataset.n = n; if (n < 30) step(n + 1); });
  new ResizeObserver(() => step(0)).observe(a);
  addEventListener('resize', () => step(0));
</script>"""
STEPS = "() => document.getElementById('a').dataset.n"
GROW = "() => { document.documentElement.style.fontSize = '40px'; }"
PLANTED = """
BIG = "() => { document.documentElement.style.setProperty('font-size', '28px'); }"
SAFE = sized("() => { document.documentElement.style.setProperty('font-size', '28px'); }")
def test_a(page):
    page.evaluate(BIG)
    page.evaluate(SAFE)
    for how in (None, BIG):
        page.evaluate(how)
    page.evaluate(sized("document.documentElement.style.fontSize = '32px'"))
    page.evaluate("document.documentElement.style.fontSize = '32px'")
    page.evaluate("() => getComputedStyle(document.body).fontSize === '32px'")
    page.add_style_tag(content="html{font-size:200%}")
    page.set_viewport_size({"width": 1, "height": 1})
    resize(page, {"width": 1, "height": 1})
    page.locator("p").evaluate_all('() => { document.body.style["font-size"] = "2em"; }')
    page.evaluate("(s) => add(s)", BIG)
    look = "body{font:20px x}"
    page.add_style_tag(content=look)
    page.evaluate("() => { document.body.style.cssText = 'font-size:20px'; }")
    page.evaluate("() => { document.documentElement.setAttribute('style', 'font-size:20px'); }")
    ctx.new_cdp_session(page).send("Emulation.setDeviceMetricsOverride", {})
page.evaluate(BIG)
"""


def _files() -> list[Path]:
    return [p for p in sorted(HERE.glob("*.py")) if p.name not in SELF]


def test_every_new_size_waits_until_the_page_is_still() -> None:
    sources = {p.name: p.read_text("utf-8") for p in _files()}
    held = size_names([ast.parse(s) for s in sources.values()])
    raw = [f"{name}:{n.lineno}" for name, s in sources.items() for n in raw_changes(s, held)]
    assert raw == []


def test_a_planted_size_change_without_a_wait_is_found() -> None:
    held = size_names([ast.parse(PLANTED)])
    assert held == {"BIG"}
    found = sorted(n.lineno for n in raw_changes(PLANTED, held))
    assert found == [5, 8, 10, 12, 13, 15, 16, 18, 19, 20, 21, 22]


def test_the_wait_ends_after_the_last_change(chromium) -> None:  # noqa: F811
    ctx = chromium.new_context(viewport={"width": 400, "height": 400})
    try:
        page = ctx.new_page()
        page.set_content(LATE)
        page.wait_for_function(f"({STEPS})() === '30'")
        page.evaluate("() => { document.getElementById('a').dataset.n = ''; }")
        page.evaluate(GROW)
        early = page.evaluate(STEPS)
        page.wait_for_function(f"({STEPS})() === '30'")
        page.evaluate("() => { document.getElementById('a').dataset.n = ''; }")
        page.evaluate(sized(GROW.replace("40px", "50px")))
        assert (early != "30", page.evaluate(STEPS)) == (True, "30")
        page.evaluate("() => { document.getElementById('a').dataset.n = ''; }")
        styled(page, "html{font-size:60px !important}")
        assert page.evaluate(STEPS) == "30"
        page.evaluate("() => { document.getElementById('a').dataset.n = ''; }")
        resize(page, {"width": 500, "height": 400})
        assert page.evaluate(STEPS) == "30"
    finally:
        ctx.close()


def test_the_wait_needs_no_scripts_and_says_when_a_page_never_rests(chromium) -> None:  # noqa: F811
    from playwright.sync_api import Error

    ctx = chromium.new_context(java_script_enabled=False)
    try:
        page = ctx.new_page()
        page.set_content("<p>x</p>")
        page.evaluate(sized(GROW))
    finally:
        ctx.close()
    ctx = chromium.new_context()
    try:
        page = ctx.new_page()
        page.set_content("<p id=a>x</p>")
        page.evaluate("() => { setInterval(() => { document.getElementById('a').id = 'a'; }, 1); }")
        with pytest.raises(
            Error,
            match="px wide, was still changing after 90 frames, [0-9]+ changes, the last: "
            'frame [0-9]+ at [0-9]+ ms: attributes id "a" -> "a" <p id="a"',
        ):
            page.evaluate(sized(GROW))
    finally:
        ctx.close()


def test_the_custom_cards_page_is_measured_only_when_it_is_still(chromium, server: Server) -> None:  # noqa: F811
    ctx = chromium.new_context(viewport={"width": 344, "height": 900}, color_scheme="dark")
    ctx.add_cookies([{"name": "mtg_session", "value": _link(server), "url": server.base}])
    try:
        page = ctx.new_page()
        open_page(page, f"{server.base}/lists/custom")
        assert page.evaluate(f"async () => {{ await ({TEXT_200})(); return ({MEASURE})(); }}") == []
    finally:
        ctx.close()
