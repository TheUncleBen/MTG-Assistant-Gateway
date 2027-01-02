from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest

from .test_cardsearch_browser import CATALOG, _chromium
from .test_editor_browser import _link
from .test_suggest_browser import Server
from .waits import open_page, settled, sized

pytest.importorskip("playwright")

SPLIT_WORDS = """(sel) => {
  const out = [];
  for (const el of document.querySelectorAll(sel)) {
    if (!el.getClientRects().length) continue;
    const walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    for (let n = walk.nextNode(); n; n = walk.nextNode()) {
      for (const m of n.nodeValue.matchAll(/[A-Za-z]+/g)) {
        const r = document.createRange();
        r.setStart(n, m.index); r.setEnd(n, m.index + m[0].length);
        if (new Set([...r.getClientRects()].map(x => Math.round(x.top))).size > 1) out.push(m[0]);
      }
    }
  }
  return out;
}"""

BOXES = """(sel) => [...document.querySelectorAll(sel)].filter(e => e.getClientRects().length).map(e => {
  const r = e.getBoundingClientRect(), p = e.parentElement.getBoundingClientRect();
  return {x: r.left, y: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height, pl: p.left, pr: p.right,
    pw: p.width, text: e.textContent.trim()};
})"""


@pytest.fixture(scope="module")
def chromium() -> Iterator[Any]:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        yield browser
        browser.close()


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Server, str]]:
    server = Server(tmp_path_factory.mktemp("install"))
    server.sf.catalog = CATALOG
    server.app.state.gateway.scan.names.set_names(CATALOG)
    server.start()
    try:
        yield server, _link(server)
    finally:
        server.stop()


@contextmanager
def install(chromium: Any, site: tuple[Server, str], app: str, width: int, px: int = 14) -> Iterator[Any]:
    server, sid = site
    ctx = chromium.new_context(viewport={"width": width, "height": 900}, has_touch=width < 600)
    ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
    page = ctx.new_page()
    try:
        open_page(page, f"{server.base}/install?for={app}")
        page.evaluate(
            sized(f"document.documentElement.style.setProperty('font-size', '{px}px', 'important')")
        )
        settled(page)
        yield page
    finally:
        ctx.close()


def test_the_picked_app_is_marked_by_its_words_and_never_filled_like_the_one_main_button(
    chromium: Any, site: tuple[Server, str]
) -> None:
    with install(chromium, site, "chatgpt", 900) as page:
        page.locator(".inst .stepsfor > summary").click()
        look = """(sel) => [...document.querySelectorAll(sel)].map(e => {
          const s = getComputedStyle(e); return [s.color, s.fontWeight, s.backgroundColor]; })"""
        picked = page.evaluate(look, ".inst .stepsfor .menu a[aria-current=true]")
        others = page.evaluate(look, ".inst .stepsfor .menu a:not([aria-current=true])")
    assert len(picked) == 1 and others
    color, weight, background = picked[0]
    assert color not in {o[0] for o in others} and weight == "700" and {o[1] for o in others} == {"400"}
    assert {o[2] for o in others} == {"rgba(0, 0, 0, 0)"}
    red, green, blue = (int(n) for n in background.removeprefix("rgb(").removesuffix(")").split(","))
    assert max(red, green, blue) - min(red, green, blue) < 12


def test_the_picked_apps_name_keeps_its_words_whole_beside_or_under_its_label(
    chromium: Any, site: tuple[Server, str]
) -> None:
    for width, px in ((320, 28), (360, 28)):
        with install(chromium, site, "skill", width, px) as page:
            assert page.locator(".inst .stepsfor > summary .v").count() == 1
            assert page.evaluate(SPLIT_WORDS, ".inst .stepsfor > summary .v") == [], (width, px)


def test_a_drop_down_narrow_in_its_own_text_puts_its_label_over_the_apps_name_with_the_chevron_beside_both(
    chromium: Any, site: tuple[Server, str]
) -> None:
    def parts(width: int, px: int, app: str = "chatgpt") -> list[dict[str, Any]]:
        with install(chromium, site, app, width, px) as page:
            return [
                page.evaluate(BOXES, f".inst .stepsfor > summary{sel}")[0] for sel in (" .sfk", " .v", "")
            ]

    for width, px in ((900, 14), (750, 28), (360, 28)):
        label, name, field = parts(width, px)
        assert name["x"] >= label["r"] and name["y"] < label["b"]
        assert field["r"] - name["r"] >= 36 - 1
    label, name, field = parts(360, 28, "skill")
    assert name["y"] >= label["b"] - 1 and name["x"] == pytest.approx(label["x"], abs=1)
    assert field["r"] - max(label["r"], name["r"]) >= 36 - 1


def test_a_steps_button_keeps_its_words_whole_at_large_text_on_a_phone(
    chromium: Any, site: tuple[Server, str]
) -> None:
    for width, px in ((360, 28), (320, 42)):
        with install(chromium, site, "claude", width, px) as page:
            assert page.locator(".inst li .actions .btn").count()
            assert page.evaluate(SPLIT_WORDS, ".inst li .actions .btn") == [], (width, px)


def test_a_lone_action_takes_the_whole_row_but_in_a_step_on_a_phone_only(
    chromium: Any, site: tuple[Server, str]
) -> None:
    for width in (360, 900, 1366):
        with install(chromium, site, "chatgpt", width) as page:
            only = page.evaluate(BOXES, ".inst .actions > .btn:only-child")
            steps = page.evaluate(BOXES, ".inst .setup .actions > .btn:only-child")
        assert only and steps
        narrower = [b for b in only if b["w"] < b["pw"] - 1]
        assert narrower == ([] if width < 600 else steps), (width, only)


def test_a_narrow_step_keeps_its_icon_and_keeps_the_word_inside(
    chromium: Any, site: tuple[Server, str]
) -> None:
    buttons = """() => [...document.querySelectorAll('.inst li .actions .btn')]
      .filter(b => b.querySelector(':scope > svg') && b.getClientRects().length).map(b => {
        const walk = document.createTreeWalker(b, NodeFilter.SHOW_TEXT), ends = [];
        for (let n = walk.nextNode(); n; n = walk.nextNode()) {
          if (n.parentElement.getBoundingClientRect().width <= 1) continue;
          const words = document.createRange(); words.selectNodeContents(n);
          ends.push(...[...words.getClientRects()].map(x => x.right));
        }
        const right = Math.max(...ends);
        return {icon: b.querySelector(':scope > svg').getClientRects().length > 0,
          out: right - b.getBoundingClientRect().right, text: b.textContent.trim()}; })"""
    with install(chromium, site, "chatgpt", 900) as page:
        roomy = page.evaluate(buttons)
    with install(chromium, site, "chatgpt", 320, 31) as page:
        narrow = page.evaluate(buttons)
    assert roomy and all(b["icon"] for b in roomy)
    assert narrow and [b for b in narrow if not b["icon"] or b["out"] > 0.5] == []


def test_copy_drops_under_its_box_when_the_two_no_longer_share_the_row(
    chromium: Any, site: tuple[Server, str]
) -> None:
    rows = """() => [...document.querySelectorAll('.inst .copyline')].filter(l => l.getClientRects().length)
      .map(l => {
        const box = l.querySelector(':scope > .copyval').getBoundingClientRect();
        const copy = l.querySelector(':scope > .btn').getBoundingClientRect();
        const row = l.getBoundingClientRect();
        return {under: copy.top >= box.bottom - 1, out: Math.max(copy.right, box.right) - row.right};
      })"""
    seen: list[dict[str, Any]] = []
    for width, px in ((900, 14), (320, 14), (320, 28)):
        with install(chromium, site, "chatgpt", width, px) as page:
            got = page.evaluate(rows)
        assert got, (width, px)
        assert [r for r in got if r["out"] > 0.5] == [], (width, px, got)
        seen += got
    assert any(r["under"] for r in seen) and any(not r["under"] for r in seen)
