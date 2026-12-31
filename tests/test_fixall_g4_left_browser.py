from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from . import test_kept_menus_2_browser as base

pytest.importorskip("playwright")

at, chromium, site = base.at, base.chromium, base.site

SIZES = [(320, 100), (320, 130), (320, 200), (340, 150), (360, 150), (360, 200), (412, 200), (720, 200)]
ALONE = """([rows, words]) => { const alone = [];
  for (const row of document.querySelectorAll(rows)) {
    const walk = document.createTreeWalker(row, 4), at = []; let n;
    while ((n = walk.nextNode())) for (let i = 0; i < n.data.length; i++) at.push([n, i, n.data[i]]);
    const text = at.map(x => x[2]).join(''), m = /^\\s*#\\d+\\s+/.exec(text);
    if (!m) continue;
    const first = at[m[0].length][0];
    for (const word of [null, ...words]) {
      if (word) first.data = word + ' ';
      const top = (node, i) => { const r = document.createRange(); r.setStart(node, i); r.setEnd(node, i + 1);
        const b = r.getBoundingClientRect(); return b.top + b.height / 2; };
      const [node, i] = at[text.indexOf('#')], here = top(node, i);
      const next = top(first, word ? 0 : at[m[0].length][1]);
      if (Math.abs(next - here) > 8) alone.push([m[0].trim(), word]);
      if (row.scrollWidth > row.clientWidth + 1 && getComputedStyle(row).display !== 'inline')
        alone.push(['too wide', word]);
    } }
  return alone; }"""
WORDS = ["Counterspell:", "Transcendence:", "Commander:", "Asmoranomardicadaistinaculdacar:"]


@pytest.mark.parametrize(("width", "zoom"), SIZES)
@pytest.mark.parametrize("path", ["/proposals", "/proposals?show=all"])
def test_a_changes_number_never_stands_alone_on_its_line(
    at: Callable[..., Any], path: str, width: int, zoom: int
) -> None:
    with at(path, width, zoom=zoom) as page:
        rows = page.locator(".pr-table .title .no").count()
        assert rows > 3
        assert page.evaluate(ALONE, [".pr-table .title .t", []]) == []
        if "show" not in path:
            assert page.evaluate(ALONE, [".pr-table .title .t", WORDS]) == []
