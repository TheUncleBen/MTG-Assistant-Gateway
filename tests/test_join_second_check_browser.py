from __future__ import annotations

import pytest

from .test_overflow_sweep_browser import server  # noqa: F401
from .test_pictures_and_tiles_browser import _open, screen  # noqa: F401
from .test_scan_look_browser import browser, gateway, opened  # noqa: F401
from .ui_matrix import TEXT_SCALE
from .waits import redrawn, resize, settled, sized

pytest.importorskip("playwright")

LONG = """() => { const n = document.querySelectorAll('.cardgrid .nm > span:first-child')[1];
  n.textContent = 'The Very Long Winded Name of a Card That Takes Many Lines'; }"""
TILES = """() => { const at = (e) => e.getBoundingClientRect(), mid = (r) => (r.top + r.bottom) / 2;
  return [...document.querySelectorAll('.cardgrid .cc')].map((li) => {
    const box = at(li), k = at(li.querySelector('.kebab'));
    const cost = li.querySelector('.mana'), pips = cost && cost.children.length ? at(cost.children[0]) : null;
    return { top: Math.round(box.top), type: at(li.querySelector('.ty')).top,
      add: at(li.querySelector('.add')).top,
      cost: pips && pips.top, trail: li.querySelector('.kebab').matches('.ww-trail'),
      right: box.right - k.right, beside: pips && Math.abs(mid(k) - mid(pips)) }; }); }"""


@pytest.mark.parametrize("size", ["s", "m", "l"])
@pytest.mark.parametrize("width,text", [(360, 1), (720, 2), (1280, 1), (1280, 2)])
def test_tiles_of_a_row_are_level(screen, server, size: str, width: int, text: int) -> None:  # noqa: F811
    server.db.set_pref("user-1", "card.size", size)
    page = screen("laptop")
    resize(page, {"width": width, "height": 900})
    _open(page, server.base, "/cards?q=s")
    if text == 2:
        page.evaluate(TEXT_SCALE, 2)
        redrawn(page)
    page.evaluate(LONG)
    redrawn(page)
    redrawn(page)
    tiles, rows = page.evaluate(TILES), {}
    for tile in tiles:
        rows.setdefault(tile["top"], []).append(tile)
    for row in rows.values():
        for part in ("type", "add", "cost"):
            seen = [t[part] for t in row if t[part] is not None] or [0]
            assert max(seen) - min(seen) <= 1, (part, row)
    trails = [t for t in tiles if t["trail"]]
    assert trails or text == 1
    assert all(abs(t["right"]) <= 1 for t in trails), trails
    assert all(t["beside"] <= 4 for t in trails if t["beside"] is not None), trails


def test_the_viewer_shows_the_cost_of_a_card_with_one_name_twice_once(screen, server) -> None:  # noqa: F811
    page = screen("laptop")
    _open(page, server.base, "/cards?q=s")
    seen = {}
    for name, cost in (
        ("A // A", " // ".join(["{4}{G}{U}"] * 2)),
        ("A // B", " // ".join(["{4}{G}{U}", "{2}{R}"])),
    ):
        page.evaluate(
            """([name, mana]) => { const p = document.querySelector('.cardgrid .pic');
              p.dataset.card = name; p.dataset.mana = mana; }""",
            [name, cost],
        )
        page.locator(".cardgrid .pic").first.click()
        title = page.locator(".cardview h3").first
        title.wait_for()
        settled(page)
        seen[name] = title.locator(".pip").count()
        page.keyboard.press("Escape")
        page.locator(".cardview:visible").wait_for(state="detached")
    assert seen == {"A // A": 3, "A // B": 5}


SCROLL = """() => [...document.querySelectorAll('.deckview.scroll .cards')]
  .map((row) => [...row.querySelectorAll('.ph')].filter((b) => b.fitKey)
    .map((b) => parseFloat(b.style.getPropertyValue('--words')) || 1)).filter((r) => r.length > 1)"""


def test_one_giant_word_does_not_shrink_the_names_of_its_row(screen, server) -> None:  # noqa: F811
    server.db.set_pref("user-1", "card.size", "s")
    page = screen("phone")
    resize(page, {"width": 360, "height": 800})
    _open(page, server.base, "/decks/42?view=scroll")
    page.evaluate(sized("(px) => { document.documentElement.style.fontSize = px + 'px' }"), 28)
    redrawn(page)
    redrawn(page)
    before = page.evaluate(SCROLL)[0]
    page.evaluate(
        """() => { const ph = [...document.querySelectorAll('.deckview.scroll .cards')]
            .map((r) => [...r.querySelectorAll('.ph')].filter((b) => b.fitKey)).find((r) => r.length > 1)[0];
          const walk = document.createTreeWalker(ph, NodeFilter.SHOW_TEXT); let t = walk.nextNode();
          while (t && !t.data.trim()) t = walk.nextNode();
          t.data = 'Asmoranomardicadaistinaculdacar'; ph.fitKey = ''; dispatchEvent(new Event('resize')); }"""
    )
    page.evaluate(sized("(px) => { document.documentElement.style.fontSize = px + 'px' }"), 28.01)
    redrawn(page)
    redrawn(page)
    after = page.evaluate(SCROLL)[0]
    assert max(before) <= 1 and after[0] > 1, (before, after)
    assert max(after[1:]) <= max(before) + 0.01 < 1, (before, after)


@pytest.mark.parametrize(
    "width,height", [(1000, 1000), (1280, 900), (1280, 1000), (1280, 1100), (1280, 1200)]
)
def test_the_printings_picture_grows_with_the_window(screen, server, width: int, height: int) -> None:  # noqa: F811
    page = screen("laptop")
    resize(page, {"width": width, "height": height})
    _open(page, server.base, "/decks/42")
    page.evaluate("() => { MtgPrintPick.open({name: 'Sol Ring', onPick() {}}) }")
    page.locator(".pptile").first.click()
    page.wait_for_selector(".ppbig")
    page.evaluate(sized("(px) => { document.documentElement.style.fontSize = px + 'px' }"), 28)
    redrawn(page)
    got = page.evaluate(
        """() => { const at = (q) => document.querySelector(q).getBoundingClientRect(), p = at('.ppbig'),
            a = at('.ppacts'), i = document.createRange();
          i.selectNodeContents(document.querySelector('.ppinfo'));
          return { w: p.width, h: p.height, aside: i.getBoundingClientRect().left - p.right,
            above: a.top - p.bottom, seen: innerHeight - a.bottom }; }"""
    )
    assert abs(got["h"] - got["w"] * 1.4) <= 2 and got["aside"] >= 8 and got["seen"] >= 0, got
    assert got["above"] >= 0, got
    assert got["w"] >= max(130, min((height - 820) * 5 / 7, 180)) - 2, got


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
