from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from . import ui_matrix as M
from .input_room import INPUT_ROOM
from .test_assistant_modes_browser import _app
from .test_deck_custom_cards import _custom
from .test_editor_browser import PNG, _link
from .test_overflow_sweep_browser import _seed
from .test_overflow_sweep_browser import server as sweep_server
from .test_scan_browser import _chromium_path
from .test_suggest_browser import Server
from .test_ui_pass_c_browser import _seed as _seed_custom
from .waits import redrawn, resize, sized

pytest.importorskip("playwright")

SIZE = "z => document.documentElement.setAttribute('data-card-size', z)"
HINT_ROOM = (
    """(i) => {
  const cs = getComputedStyle(i), c = document.createElement('canvas').getContext('2d');
  c.font = `${cs.fontStyle} ${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`;
  return """
    + INPUT_ROOM
    + """(i) -
    c.measureText(i.placeholder).width; }"""
)


@pytest.fixture(scope="module")
def site(tmp_path_factory) -> Iterator[tuple[Any, str, Any]]:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    made = sweep_server._get_wrapped_function()(tmp_path_factory.mktemp("look"))
    server = next(made)
    sid, _ = _seed(server)
    server.app.state.gateway.decks.archidekt_budget.per_window = 100_000
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        yield server, sid, browser
        browser.close()
    next(made, None)


@pytest.fixture
def visit(site) -> Iterator[Any]:
    server_, sid, browser = site
    contexts = []

    def go(path: str, width: int, text: float = 1, *, touch: bool = True, size: str = "") -> Any:
        kw = {d.key: d for d in M.DISPLAYS}["phone" if touch else "laptop"].context()
        kw["viewport"] = {"width": width, "height": 900}
        ctx = browser.new_context(**kw)
        contexts.append(ctx)
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server_.base}])
        ctx.route(
            re.compile(r"https://cards\.scryfall\.io/.*"),
            lambda r: r.fulfill(status=200, content_type="image/png", body=PNG),
        )
        page = ctx.new_page()
        M.open_page(page, server_.base + path)
        if size:
            page.evaluate(SIZE, size)
        if text > 1:
            page.evaluate(M.TEXT_SCALE, text)
        redrawn(page)
        return page

    yield go
    for ctx in contexts:
        ctx.close()


MENUS = """() => [...document.querySelectorAll('ul.decklist.grid .deck > .kebab')]
  .filter(k => k.offsetWidth).map(k => { const d = k.parentElement;
    return [k.getBoundingClientRect().top - d.querySelector('.thumb').getBoundingClientRect().bottom,
      d.matches('.wide-word')]; })"""
PICTURES = """() => [...document.querySelectorAll('ul.decklist.grid .deck')]
  .filter(d => d.offsetWidth).map(d => {
  const t = d.querySelector('.thumb').getBoundingClientRect(), r = d.getBoundingClientRect();
  return {left: t.left - r.left, right: r.right - t.right, w: t.width, h: t.height}; })"""


@pytest.mark.parametrize("path", ["/decks", "/precons"])
@pytest.mark.parametrize(
    ("width", "size"),
    [
        (320, "s"),
        (360, "m"),
        (412, "s"),
        (412, "m"),
        (412, "l"),
        (500, "m"),
        (560, "s"),
        (560, "m"),
        (560, "l"),
        (599, "m"),
    ],
)
def test_a_decks_picture_fills_its_tile_on_a_phone(visit, path: str, width: int, size: str) -> None:
    page = visit(path, width, size=size)
    normal = page.evaluate(PICTURES)
    menus = page.evaluate(MENUS)
    assert menus and all(-1 <= gap and (gap <= 24 or moved) for gap, moved in menus), menus
    assert normal and all(p["left"] <= 2 and p["right"] <= 2 for p in normal), normal
    page.evaluate(M.TEXT_SCALE, 2)
    redrawn(page)
    large = page.evaluate(PICTURES)
    assert [(round(p["w"]), round(p["h"])) for p in large] == [(round(p["w"]), round(p["h"])) for p in normal]


GAPS = """() => {
  const parts = [...document.querySelectorAll('.banner .rows .row > *')].filter(e => e.offsetWidth).map(e => {
    const g = document.createRange(); g.selectNodeContents(e); return g.getBoundingClientRect(); });
  const first = parts[0].top + parts[0].height / 2;
  const line = parts.filter(r => Math.abs(r.top + r.height / 2 - first) < 6);
  return line.slice(1).map((r, i) => r.left - line[i].right); }"""


@pytest.mark.parametrize("width", [360, 412, 560])
def test_the_gaps_in_a_decks_facts_line_are_equal(visit, width: int) -> None:
    page = visit("/decks/42", width)
    gaps = page.evaluate(GAPS)
    assert len(gaps) >= 2 and max(gaps) - min(gaps) <= 2, gaps


REACH = """() => { const a = document.querySelector('.banner .rows .owner-sm'), r = a.getBoundingClientRect();
  const y = r.top + r.height / 2; let x = r.right - 1, n = 0;
  while (n < 80 && document.elementFromPoint(x - n, y) === a) n++;
  return {across: n, tall: r.height}; }"""


@pytest.mark.parametrize("width", [320, 360, 412])
def test_the_owners_name_still_takes_a_44_px_tap(visit, width: int) -> None:
    got = visit("/decks/42", width).evaluate(REACH)
    assert got["across"] >= 43 and got["tall"] >= 44, got


LINES = """() => [...document.querySelectorAll('.yrow.app .val')].map(v => {
  const g = document.createRange(); g.selectNodeContents(v);
  return [v.innerText, new Set([...g.getClientRects()].map(r => Math.round(r.top))).size]; })"""


@pytest.mark.parametrize("width", [320, 360, 412])
def test_an_assistants_mode_keeps_one_line_on_a_phone(site, visit, width: int) -> None:
    server_, cid = site[0], f"c-claude-{width}"
    server_.db = server_.app.state.gateway.db
    _app(server_, cid, "Claude", "https://claude.ai/api/mcp/auth_callback", opened=True)
    server_.db.set_assistant_mode("user-1", "claude", "semi")
    lines = visit("/account/assistants", width).evaluate(LINES)
    server_.db.revoke_client_for_user("user-1", cid)
    server_.db.forget_assistant("user-1")
    assert ["Apply low-risk changes without asking", 1] in lines, lines


NAMED = """() => { const w = document.querySelector('.brand .word').getBoundingClientRect(),
  b = document.querySelector('.brand').getBoundingClientRect(), i = document.querySelector('#site-q');
  return {name: w.width > 0 && w.bottom <= b.bottom + 1 && w.right <= b.right + 1, hint: i.placeholder,
    tall: document.querySelector('.topbar').offsetHeight}; }"""


@pytest.mark.parametrize("width", [900, 940, 1000, 1060, 1080])
def test_the_server_name_shows_beside_a_whole_search_hint(visit, width: int) -> None:
    page = visit("/guide", width, touch=False)
    got = page.evaluate(NAMED)
    assert got["name"] and got["hint"] == "Cards and decks" and got["tall"] <= 52, got
    assert page.evaluate("() => document.documentElement.scrollWidth") <= width


def test_the_server_name_gives_way_where_the_search_hint_would_not_fit(visit) -> None:
    page = visit("/guide", 940, touch=False)
    page.evaluate(
        "() => { document.querySelector('.brand .word').textContent = 'A very long server name '.repeat(5); }"
    )
    resize(page, {"width": 930, "height": 900})
    redrawn(page)
    redrawn(page)
    got = page.evaluate(NAMED)
    assert not got["name"] and got["hint"] == "Cards and decks", got


COLUMNS = """() => new Set([...document.querySelectorAll('.deckview.stacks .c')].filter(c => c.offsetWidth)
  .map(c => Math.round(c.getBoundingClientRect().left / 20))).size"""


@pytest.mark.parametrize("text", [1, 2])
@pytest.mark.parametrize("width", [570, 590, 600])
def test_large_stacks_stand_two_beside_each_other_on_a_wide_phone(visit, width: int, text: int) -> None:
    page = visit("/decks/42?view=stacks", width, text, size="l")
    assert page.evaluate(COLUMNS) == 2
    assert page.evaluate("() => document.documentElement.scrollWidth") <= width


@pytest.mark.parametrize("width", [360, 412, 1280])
def test_homes_buttons_stand_at_the_right(visit, width: int) -> None:
    page = visit("/", width, touch=width < 1000)
    edges = page.evaluate(
        """() => ['.home .needs li .go', '.home .connect .wdg .go .btn:last-child'].map(q => {
          const all = [...document.querySelectorAll(q)].filter(e => e.offsetWidth), e = all[0];
          if (!e) return null; const p = e.closest('.panel, section, li').getBoundingClientRect();
          return Math.round(p.right - e.getBoundingClientRect().right); })"""
    )
    assert all(e is not None and 0 <= e <= 28 for e in edges), edges


FOILS = """() => [...document.querySelectorAll('.deckview .c:has(> .finish)')].map(c => {
  const r = c.getBoundingClientRect(), f = c.querySelector(':scope > .finish').getBoundingClientRect();
  const o = c.querySelector(':scope > .owned'), d = o && o.getBoundingClientRect();
  return {wide: r.width, high: r.height, left: f.left - r.left,
    right: r.right - f.right, bottom: r.bottom - f.bottom,
    words: ((t) => t ? t.getBoundingClientRect().bottom - r.top : 0)(c.querySelector(':scope > .ph .t')),
    tall: f.height,
    clear: !d || d.right <= f.left || d.bottom <= f.top}; })"""


@pytest.mark.parametrize("text", [1, 2])
@pytest.mark.parametrize("size", ["s", "m", "l"])
@pytest.mark.parametrize("view", ["grid", "stacks"])
@pytest.mark.parametrize("width", [320, 412])
def test_the_foil_mark_stands_at_the_bottom_left_and_in_a_stack_under_the_name(
    visit, width: int, view: str, size: str, text: int
) -> None:
    marks = visit(f"/decks/42?view={view}", width, text, size=size).evaluate(FOILS)
    assert marks, view
    for m in marks:
        assert m["left"] >= 0 and m["clear"], marks
        if view == "stacks":
            under = max(0.5 * m["wide"], m["words"] + 1.6 * m["tall"])
            assert m["right"] >= 0 and m["high"] - m["bottom"] <= under, marks
        else:
            assert m["right"] > 0.25 * m["wide"] and m["bottom"] <= 12, marks


CORNERS = """() => [...document.querySelectorAll('.deckview .c')].map(c => {
  const q = c.querySelector(':scope > .qty'), r = q.getBoundingClientRect(), a = c.getBoundingClientRect();
  const g = document.createRange(); g.selectNodeContents(q); const t = g.getBoundingClientRect();
  return {copies: +c.dataset.qty, says: q.textContent, leg: Math.max(r.width, r.height) / (a.width - 4),
    inside: !r.width || (t.right - r.left) + (t.bottom - r.top) - t.height * .3 <= r.width + 1.5,
    size: getComputedStyle(q).fontSize}; })"""


@pytest.mark.parametrize("size", ["s", "m", "l"])
@pytest.mark.parametrize("view", ["grid", "stacks", "scroll"])
def test_a_card_shows_its_number_from_two_copies_and_ends_it_before_the_name(visit, view, size) -> None:
    page = visit(f"/decks/42?view={view}", 412, size=size)
    seen = page.evaluate(CORNERS)
    assert {c["copies"] > 1 for c in seen} == {True, False}
    for c in seen:
        assert c["leg"] == 0 if c["copies"] < 2 else 0.14 <= c["leg"] <= 0.156, c
        assert c["says"] == str(c["copies"]) and c["inside"], c
    page.evaluate(M.TEXT_SCALE, 2)
    redrawn(page)
    large = page.evaluate(CORNERS)
    assert [round(c["leg"], 2) for c in large] == [round(c["leg"], 2) for c in seen]
    assert all(c["inside"] for c in large), large


ROWS = """() => { const rows = {}; for (const e of document.querySelectorAll('.banner .social > .soc')) {
  if (!e.offsetWidth) continue;
  const r = e.getBoundingClientRect(), i = e.querySelector('svg').getBoundingClientRect();
  const w = e.querySelector('span'), g = document.createRange(); g.selectNodeContents(w);
  const lines = new Set([...g.getClientRects()].map(q => Math.round(q.top))).size;
  (rows[Math.round(r.top)] ||= []).push({x: r.left, says: w.innerText.split(' ')[0], tall: r.height, lines,
    under: w.getBoundingClientRect().top >= i.bottom - 2, spill: e.scrollWidth - e.clientWidth}); }
  return Object.keys(rows).sort((a, b) => a - b).map(k => rows[k].sort((a, b) => a.x - b.x)); }"""
FOUR = ["Like", "Bookmark", "Comments", "Proposals"]


@pytest.mark.parametrize("width", [320, 360, 412, 560])
@pytest.mark.parametrize("deck", [42, 47])
def test_like_bookmark_comments_and_proposals_share_one_row_on_a_phone(visit, deck: int, width: int) -> None:
    page = visit(f"/decks/{deck}", width)
    rows = page.evaluate(ROWS)
    assert [b["says"] for b in rows[0]] == FOUR, rows
    assert [[b["says"] for b in row] for row in rows[1:]] == ([] if deck == 42 else [["Follow"]]), rows
    steps = page.evaluate(
        "() => [...document.querySelectorAll('.banner .social > .soc')].filter(e => e.offsetWidth)"
        ".map(e => e.querySelector('span').innerText.split(' ')[0])"
    )
    assert steps == [b["says"] for row in rows for b in row]
    assert all(b["under"] and b["lines"] == 1 and b["tall"] >= 44 and b["spill"] <= 0 for b in rows[0]), rows


@pytest.mark.parametrize("width", [320, 412])
def test_the_four_buttons_stand_two_by_two_at_large_text(visit, width: int) -> None:
    rows = visit("/decks/42", width, 2).evaluate(ROWS)
    assert [[b["says"] for b in row] for row in rows] == [FOUR[:2], FOUR[2:]], rows
    assert all(b["lines"] == 1 and b["spill"] <= 0 for row in rows for b in row), rows


@pytest.mark.parametrize("text", [1, 2])
@pytest.mark.parametrize("width", [320, 412])
def test_the_add_field_says_add_a_card_only_where_it_fits(visit, width: int, text: int) -> None:
    page = visit("/decks/42", width, text)
    quick = page.locator("#quick").first
    assert quick.get_attribute("data-ph-full") == "Add a card"
    assert quick.get_attribute("placeholder") == "Add a card" and quick.evaluate(HINT_ROOM) >= 0
    page.add_style_tag(content="#quick{width:5em!important;min-width:0!important;flex:none!important}")
    redrawn(page)
    redrawn(page)
    assert quick.get_attribute("placeholder") == "Name"


@pytest.mark.parametrize(("width", "touch", "marked"), [(412, True, False), (1280, False, True)])
def test_the_binder_highlights_all_cards_only_beside_its_cards(visit, width, touch, marked) -> None:
    page = visit("/binder", width, touch=touch)
    got = page.evaluate(
        "() => [...document.querySelectorAll('.bn .ygrp .yrow.on')].filter(e => e.offsetWidth)"
        ".map(e => [getComputedStyle(e).backgroundColor, e.getAttribute('aria-current')])"
    )
    assert got and all((bg != "rgba(0, 0, 0, 0)") is marked and here for bg, here in got), got


@pytest.mark.parametrize("text", [1, 2])
def test_a_filter_row_always_shows_what_its_number_is(visit, text: int) -> None:
    page = visit("/cards?st=pow&sto=gt&pc=usd&po=lt", 320, text)
    opener = page.locator(".sp-open").first
    if opener.is_visible():
        opener.click()
    seen = 0
    for width in (320, 360, 412, 484, 560, 600, 673, 800, 884, 1024, 1280):
        resize(page, {"width": width, "height": 900})
        page.evaluate("() => document.querySelectorAll('.cs details').forEach(d => { d.open = true; })")
        redrawn(page)
        for name, hint in (("stv", "Value"), ("pv", "Amount")):
            field = page.locator(f"input[name={name}]").first
            if not field.is_visible():
                continue
            seen += 1
            assert field.get_attribute("placeholder") == hint and field.evaluate(HINT_ROOM) >= 0, (
                width,
                name,
            )
            assert field.get_attribute("data-ph") is None, "a field without a label or icon keeps its hint"
    assert seen >= 8, seen


def test_the_top_bar_script_names_no_style_that_nothing_uses() -> None:
    src = Path(__file__).parents[1] / "src" / "mtg_gateway"
    assert "wbar:not(.inline)" not in (src / "static" / "topbar.js").read_text(encoding="utf-8")


ONE_CATEGORY = """() => {
  const view = document.querySelector('.deckview.stacks');
  const kept = [...view.children].find((s) => s.querySelector('.c')?.offsetWidth);
  const zone = document.createElement('section');
  zone.className = 'stack';
  zone.style.cssText = 'height:70px;break-before:avoid';
  for (const s of view.children) if (s !== kept) s.style.display = 'none';
  kept.after(zone);
}"""

FIRST_CARD = """() => { const v = document.querySelector('.deckview.stacks');
  const c = [...v.querySelectorAll('.c')].find((x) => x.offsetWidth);
  return [c.getBoundingClientRect().width, v.style.maxWidth]; }"""


@pytest.mark.parametrize("size", ["s", "m", "l"])
@pytest.mark.parametrize("width", [412, 600])
def test_a_card_keeps_its_size_when_one_category_is_left_in_view(visit, width: int, size: str) -> None:
    page = visit("/decks/42?view=stacks", width, size=size)
    room_sets_the_size = (width, size) == (600, "l")
    if room_sets_the_size:
        page.evaluate(M.TEXT_SCALE, 2)
        redrawn(page)
        redrawn(page)
    before, _ = page.evaluate(FIRST_CARD)
    page.evaluate(ONE_CATEGORY)
    if not room_sets_the_size:
        page.evaluate(M.TEXT_SCALE, 2)
    redrawn(page)
    redrawn(page)
    after, held = page.evaluate(FIRST_CARD)
    assert abs(after - before) <= 0.5, (before, after, held)


CUT_WORDS = """() => { const cut = [], under = [];
  for (const d of document.querySelectorAll('ul.decklist.grid .deck')) {
    const wide = d.clientWidth - 26.5, dots = [...d.querySelectorAll(':scope > .kebab circle')]
      .map(c => c.getBoundingClientRect());
    for (const e of d.querySelectorAll('.info .name, .info .fmt, .info .sub')) {
      const walk = document.createTreeWalker(e, NodeFilter.SHOW_TEXT);
      for (let t; (t = walk.nextNode());) for (const m of t.data.matchAll(/[^\\s-]+/g)) {
        const g = document.createRange(); g.setStart(t, m.index); g.setEnd(t, m.index + m[0].length);
        const parts = [...g.getClientRects()].filter(r => r.width), 
          long = parts.reduce((n, r) => n + r.width, 0);
        const rows = new Set(parts.map(r => Math.round(r.top))).size;
        if (rows > 1 && (long < wide - 1 || rows > Math.ceil(long / wide + 0.35)))
          cut.push([m[0], rows, long, wide]);
        if (parts.some(r => dots.some(k => r.right > k.left && r.left < k.right && r.bottom > k.top &&
          r.top < k.bottom))) under.push(m[0]);
      } } }
  return {cut, under}; }"""


@pytest.mark.parametrize("text", [1, 2])
@pytest.mark.parametrize("size", ["s", "m"])
@pytest.mark.parametrize("width", [320, 360, 412, 493, 600])
@pytest.mark.parametrize("path", ["/decks", "/precons"])
def test_a_deck_tile_cuts_no_word_that_fits_its_width(
    visit, path: str, width: int, size: str, text: int
) -> None:
    page = visit(path, width, size=size)
    page.evaluate(M.TEXT_SCALE, text)
    redrawn(page)
    redrawn(page)
    assert page.locator("ul.decklist.grid .deck .fmt").count()
    assert page.evaluate(CUT_WORDS) == {"cut": [], "under": []}


@pytest.fixture(scope="module")
def custom_cards(site, tmp_path_factory) -> Iterator[tuple[str, str]]:
    server = Server(tmp_path_factory.mktemp("custom"), writes_enabled=True)
    _seed_custom(server.ark)
    long = {
        "frontSuperTypes": "Legendary",
        "frontTypes": "Artifact Creature",
        "frontSubTypes": "Human Advisor",
    }
    server.ark.decks[42]["customCards"] = [
        {
            "id": 3100 + i,
            "quantity": 1 + 2 * (i % 2),
            "categories": ["Ramp"],
            "card": _custom(41 + i, name, **kind),
        }
        for i, (name, kind) in enumerate(
            [("Grizzled Mentor", {}), ("Mentor of Reaches", {}), ("Old Ranger", long), ("Young Ranger", long)]
        )
    ]
    server.start()
    try:
        yield server.base, _link(server)
    finally:
        server.stop()


BADGES = """() => [...document.querySelectorAll('.deckview .c.custom')].map(c => {
  const box = c.getBoundingClientRect();
  const b = c.querySelector(':scope > .custom-badge').getBoundingClientRect();
  const g = document.createRange(); g.selectNodeContents(c.querySelector('.ph'));
  const texts = [...g.getClientRects()].filter(r => r.width && r.height);
  return {name: c.dataset.card, inside: b.left >= box.left && b.right <= box.right && b.bottom <= box.bottom,
    over: texts.filter(r => r.right > b.left + .5 && r.left < b.right - .5 && r.bottom > b.top + .5 &&
      r.top < b.bottom - .5).length}; })"""


@pytest.mark.parametrize("text", [1, 2])
@pytest.mark.parametrize("size", ["s", "m", "l"])
@pytest.mark.parametrize("view", ["grid", "stacks"])
@pytest.mark.parametrize("width", [320, 412, 1280])
def test_the_custom_badge_covers_no_word_of_its_card(
    site, custom_cards, width: int, view: str, size: str, text: int
) -> None:
    base, sid = custom_cards
    context = site[2].new_context(viewport={"width": width, "height": 900})
    try:
        context.add_cookies([{"name": "mtg_session", "value": sid, "url": base}])
        page = context.new_page()
        M.open_page(page, f"{base}/decks/42?view={view}")
        page.evaluate(SIZE, size)
        if text > 1:
            page.evaluate(M.TEXT_SCALE, text)
        redrawn(page)
        redrawn(page)
        badges = page.evaluate(BADGES)
        assert badges and all(b["inside"] and not b["over"] for b in badges), badges
    finally:
        context.close()


HEADINGS = """() => {
  const roomy = (h) => { const m = h.querySelector('.meta'), k = h.querySelector('.kebab');
    if (!m || !k) return false;
    const g = document.createRange(); g.selectNodeContents(m);
    const line = [...g.getClientRects()].reduce((n, r) => n + r.width, 0);
    return line + k.offsetWidth + 8 <= h.clientWidth; };
  return [...document.querySelectorAll('.deckview.stacks .stackhead')].filter(h => h.offsetWidth)
  .map(h => { const g = document.createRange(); g.selectNodeContents(h.querySelector('.title'));
    return [h.querySelector('.title').textContent.trim(), h.offsetHeight,
      new Set([...g.getClientRects()].map(r => Math.round(r.top))).size,
      !!h.querySelector('.ww-below'), roomy(h)]; }); }"""


@pytest.mark.parametrize("width", [320, 412])
def test_a_stacks_menu_button_stands_beside_the_line_that_has_room_for_it(visit, width: int) -> None:
    page = visit("/decks/42?view=stacks", width, 2, size="m")
    redrawn(page)
    heads = page.evaluate(HEADINGS)
    assert heads and not any(below and roomy for _, _, _, below, roomy in heads), heads
    assert any(not below for _, _, _, below, _ in heads), heads


GROW = "t => { document.documentElement.style.setProperty('font-size', t, 'important'); }"


def test_a_stack_heading_stays_whole_when_the_text_grows_step_by_step(visit) -> None:
    page = visit("/decks/42?view=stacks", 360, size="m")
    for text in ("28px", "32px", "28px"):
        page.evaluate(sized(GROW), text)
        redrawn(page)
        heads = page.evaluate(HEADINGS)
        assert heads and all(rows == 1 for name, _, rows, *_ in heads if " " not in name), (text, heads)


ON_TILE = """() => [...document.querySelectorAll('ul.decklist.grid .deck')].map(d => {
  const k = d.querySelector(':scope > .kebab').getBoundingClientRect(), t = d.getBoundingClientRect();
  return Math.round(t.bottom - k.bottom); })"""


@pytest.mark.parametrize("path", ["/decks", "/precons"])
@pytest.mark.parametrize("text", [1, 2])
def test_a_tiles_menu_button_follows_a_change_of_size_and_stays_on_its_tile(
    visit, path: str, text: int
) -> None:
    page = visit(path, 360, text, size="s")
    for size in ("m", "l", "s", "l"):
        page.evaluate(SIZE, size)
        redrawn(page)
        redrawn(page)
        assert page.evaluate(CUT_WORDS) == {"cut": [], "under": []}, size
        assert min(page.evaluate(ON_TILE)) >= 0, size
