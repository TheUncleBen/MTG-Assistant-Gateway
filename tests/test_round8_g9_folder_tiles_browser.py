from __future__ import annotations

import pytest

from .test_overflow_sweep_browser import server
from .test_round8_g9_look_browser import show
from .ui_matrix import TEXT_SCALE
from .waits import frame, still

pytest.importorskip("playwright")

__all__ = ["server", "show"]

LONG = "Archiveddecksnolongerplayedbutkeptforreference"
NAMES = {
    "seeded": [],
    "plain": ["Commander", "Precons", "Theorycrafting", "Old decks"],
    "long": ["Commander", LONG, "Precons", "Commander decks in progress", "cEDH", "Old decks"],
}
FILL = """(names) => {
  const list = document.querySelector('ul.folderlist'), first = list.children[0];
  if (names.length) list.replaceChildren(...names.map((name) => {
    const li = first.cloneNode(true); li.querySelector('.name').textContent = name; return li; }));
}"""
LOOK = """() => [...document.querySelectorAll('ul.folderlist .folder')].map((li) => {
  const at = (q) => li.querySelector(q).getBoundingClientRect(), ic = at('.ic'), name = at('.name');
  const a = li.querySelector('a'), s = getComputedStyle(a), dots = at('.kebab');
  const t = li.querySelector('.name').firstChild, g = document.createRange();
  const torn = [...t.data.matchAll(/\\S+/g)].filter((m) => {
    g.setStart(t, m.index); g.setEnd(t, m.index + m[0].length);
    const q = [...g.getClientRects()].filter((r) => r.width > 0);
    return new Set(q.map((r) => Math.round(r.top))).size > 1
      && q.reduce((n, r) => n + r.width, 0) <= a.clientWidth - 2 * parseFloat(s.paddingLeft) - 2; });
  g.selectNodeContents(t);
  const ink = [...g.getClientRects()];
  return { under: name.top >= ic.bottom - 1, torn: torn.length,
    hit: ink.some((r) => r.right > dots.left + 1 && r.bottom > dots.top + 1 && r.top < dots.bottom - 1),
    out: dots.right > li.getBoundingClientRect().right || ink.some((r) => r.right > dots.right + 8) };
})"""


@pytest.mark.parametrize("size", ["m", "s", "l"])
@pytest.mark.parametrize("names", ["seeded", "plain", "long"])
@pytest.mark.parametrize("text", [1, 2])
def test_folder_tiles_change_their_arrangement_at_one_width_only(
    show, text: int, names: str, size: str
) -> None:
    page = show("/decks", "laptop")
    page.evaluate("(s) => { document.documentElement.dataset.cardSize = s; }", size)
    page.evaluate(FILL, NAMES[names])
    if text > 1:
        page.evaluate(TEXT_SCALE, text)
    seen: list[tuple[int, bool]] = []
    for width in range(320, 1921, 10):
        page.set_viewport_size({"width": width, "height": 900})
        frame(page)
        still(page)
        tiles = page.evaluate(LOOK)
        assert tiles and len({t["under"] for t in tiles}) == 1, (width, tiles)
        assert not any(t["torn"] or t["hit"] or t["out"] for t in tiles), (width, tiles)
        seen.append((width, tiles[0]["under"]))
    turns = [b for a, b in zip(seen, seen[1:], strict=False) if a[1] != b[1]]
    print("TURNS", names, size, text, seen[0], turns)
    assert len(turns) <= 1 and not any(under for _, under in turns), turns


@pytest.mark.parametrize("text", [1, 2])
def test_folder_rows_of_the_list_change_their_arrangement_at_one_width_only(show, text: int) -> None:
    page = show("/decks?view=list", "laptop")
    page.evaluate(FILL, NAMES["long"])
    if text > 1:
        page.evaluate(TEXT_SCALE, text)
    seen = []
    for width in range(320, 1921, 40):
        page.set_viewport_size({"width": width, "height": 900})
        frame(page)
        still(page)
        tiles = page.evaluate(LOOK)
        assert tiles and len({t["under"] for t in tiles}) == 1, (width, tiles)
        assert not any(t["torn"] or t["hit"] or t["out"] for t in tiles), (width, tiles)
        seen.append(tiles[0]["under"])
    assert seen == sorted(seen, reverse=True), seen
