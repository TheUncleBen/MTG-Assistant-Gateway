from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest

from mtg_gateway import report_page as rp
from mtg_gateway import report_view as rv
from mtg_gateway import theme
from mtg_gateway.companion import stats_strip

from .test_kept_topbar_suggest_browser import chromium, made_page, server
from .test_report_page import forge_enough_games
from .test_report_solo_forge import FORGE_SOLO
from .test_report_view import report
from .test_reports_browser import FORGE_DONE
from .test_suggest_browser import Server
from .waits import sized

pytest.importorskip("playwright")

__all__ = ["chromium", "server"]

SOLO = {"status": "complete"}
KINDS: dict[str, dict[str, Any]] = {
    "solo test": SOLO,
    "forge": {"status": "complete", "forge": forge_enough_games()},
    "few forge games": {"status": "complete", "forge": FORGE_DONE},
    "solo in forge": {"status": "complete", "forge": forge_enough_games(), "forge_solo": FORGE_SOLO},
    "forge running": {"status": "running", "forge": {"state": "running"}},
    "forge failed": {"status": "partial", "forge": {"state": "failed", "error": "stopped"}},
    "research running": {"status": "running", "research": "running", "goldfish": None, "validation": None},
    "no solo test": {"status": "failed", "goldfish": None, "validation": None},
    "pasted list": {"status": "complete", "deck_id": "pasted"},
    "two versions": {
        "status": "complete",
        "comparison": {"tool": "goldfish_ab", "ok": True, "text": "# A/B\n\n## Deltas\n- kill turn -1"},
        "source": {"a": "Old", "b": "New"},
    },
}
HEADINGS = """() => { document.querySelectorAll('details').forEach(d => { d.open = true; });
  const px = e => parseFloat(getComputedStyle(e).fontSize) * (e.currentCSSZoom || 1), out = [];
  document.querySelectorAll('.report :is(h1,h2,h3,h4,h5,h6), .h2h-page :is(h1,h2,h3)').forEach(h => {
    if (!h.getClientRects().length || h.closest('.sr-only')) return;
    out.push({level: Number(h.tagName[1]), text: h.textContent.trim().slice(0, 40), px: px(h),
      parts: Math.max(0, ...[...h.querySelectorAll('*')].map(px))}); });
  const words = [...document.querySelectorAll('.report :is(p,li), .h2h-page :is(p,li)')]
    .filter(e => e.getClientRects().length && !e.closest('.sr-only, .tile, .tiles'));
  const body = Math.max(px(document.body), ...words.map(px));
  return out.map(h => ({...h, body})); }"""


def _report(kind: str) -> dict[str, Any]:
    r = report(**json.loads(json.dumps(KINDS[kind])))
    r["stats"] = {**r["stats"], "price_total": 344.0, "game_changers": []}
    return r


def _keep_their_order(got: list[dict[str, Any]]) -> None:
    assert got and got[0]["level"] == 1, got
    above: dict[int, dict[str, Any]] = {}
    for h in got:
        above = {n: x for n, x in above.items() if n < h["level"]}
        for x in above.values():
            assert h["px"] <= x["px"] + 0.05, (x, h)
        assert h["parts"] <= h["px"] + 0.05, h
        assert h["px"] >= h["body"] - 0.05, h
        above[h["level"]] = h


@contextmanager
def _live(chromium: Any, server: Server, body: str, width: int, text: int) -> Iterator[Any]:
    style = rv.REPORT_CSS + rp.REPORT_PAGE_CSS + rp.HEAD_TO_HEAD_CSS + f"html{{font-size:{text}px}}"
    wrapped = f"<main class='wrap ui-wide'>{body}</main>"
    with made_page(chromium, server, wrapped, style=style, width=width, phone=width < 600) as page:
        yield page


@pytest.mark.parametrize("kind", sorted(KINDS))
def test_no_heading_of_a_report_is_bigger_than_the_one_above_it(
    chromium: Any,
    server: Server,
    kind: str,
) -> None:
    r = _report(kind)
    body = rp.report_page_html(r, stats_html=stats_strip(r["stats"]))
    for width, text in ((320, 28), (360, 28), (412, 28), (600, 28), (360, 14), (1280, 28)):
        with _live(chromium, server, body, width, text) as page:
            got = page.evaluate(HEADINGS)
            assert {1, 2, 3} <= {h["level"] for h in got}, got
            _keep_their_order(got)


@pytest.mark.parametrize("name", ["Liesa Test Deck", "Superlongunbrokendecknamewithoutanyspaceatall"])
def test_a_head_to_head_keeps_the_order_of_its_headings(chromium: Any, server: Server, name: str) -> None:
    a = {**_report("forge"), "deck_name": name}
    body = rp.head_to_head_html(a, {**a, "report_id": "rep_b"})
    for width, text in ((320, 28), (360, 28), (360, 21), (360, 14), (1280, 28)):
        with made_page(
            chromium,
            server,
            f"<main class='wrap ui-wide'>{body}</main>",
            style=rv.REPORT_CSS + rp.HEAD_TO_HEAD_CSS + f"html{{font-size:{text}px}}",
            width=width,
            phone=width < 600,
        ) as page:
            _keep_their_order(page.evaluate(HEADINGS))
            assert page.evaluate("document.documentElement.scrollWidth") <= width


@pytest.mark.parametrize("kind", sorted(KINDS))
def test_no_heading_of_a_downloaded_report_is_bigger_than_the_one_above_it(
    chromium: Any,
    kind: str,
) -> None:
    r = _report(kind)
    saved = rv.report_export_html(r, stats_html=stats_strip(r["stats"]), theme_css=theme.VIZ_CSS)
    for width, text in ((320, 32), (360, 32), (412, 32), (360, 16), (1280, 32)):
        ctx = chromium.new_context(viewport={"width": width, "height": 900})
        try:
            page = ctx.new_page()
            page.set_content(saved)
            page.evaluate(sized("px => { document.documentElement.style.fontSize = px + 'px'; }"), text)
            _keep_their_order(page.evaluate(HEADINGS))
        finally:
            ctx.close()


@pytest.mark.parametrize(
    "letters,width,text", [(26, 320, 14), (26, 600, 14), (26, 600, 28), (26, 1280, 28), (33, 360, 14)]
)
def test_a_long_deck_name_shrinks_to_the_body_text_before_it_splits(
    chromium: Any, server: Server, letters: int, width: int, text: int
) -> None:
    name = "Superlongunbrokendecknamewithoutanyspaceatall"[:letters]
    a = {**_report("forge"), "deck_name": name}
    body = rp.head_to_head_html(a, {**a, "report_id": "rep_b"})
    with _live(chromium, server, body, width, text) as page:
        for head in page.locator(".h2h-side h2").all():
            lines = head.evaluate(
                "h => { const r = document.createRange(); r.selectNodeContents(h);"
                " return new Set([...r.getClientRects()].map(x => Math.round(x.top))).size; }"
            )
            assert lines == 1, name
