# ruff: noqa: E501
from __future__ import annotations

import copy

import pytest

from mtg_gateway.pages import card_summary

from . import test_card_browser as pb
from . import ui_cards as C
from . import ui_matrix as M
from .test_consent_browser import _launch
from .waits import frame, poll, settled, sized

FONTS = ('Lato, "Liberation Sans"', '"Liberation Sans"')
WIDE = (
    "fold-600",
    "fold-673",
    "fold-720",
    "fold-800",
    "fold-884",
    "fold-open",
    "tablet",
    "laptop",
    "desktop",
)
ROWS = [
    {"kind": "add", "name": "Arcane Signet", "qty": 1},
    {"kind": "add", "name": "Island", "qty": 12, "category": "Lands", "printing": "(cmr 507)"},
    {"kind": "remove", "name": "Forest", "qty": 1},
    {"kind": "add", "name": "Islend", "qty": 1, "guessed_from": "Islnd"},
    {"kind": "remove", "name": "Mox Nothing", "qty": 2, "missing": True},
    {"kind": "add", "name": "Opt", "qty": 1, "unchecked": True},
    {"kind": "change", "name": "Sol Ring", "before": 1, "after": 3},
    {
        "kind": "change",
        "name": "Aesi, Tyrant of Gyre Strait",
        "printing": "(cmr 365, Foil)",
        "before": 15,
        "after": 14,
    },
    {"kind": "add", "name": "Swamp", "qty": 2, "zone": "side"},
    {"kind": "remove", "name": "Lurrus", "qty": 1, "companion_card": True},
    {
        "kind": "add",
        "name": "Bolt",
        "qty": 1,
        "tag": "Combo (#00ff00)",
        "breaks": ["not legal", "one copy only"],
    },
    {"kind": "change", "name": "Sakashima of a Thousand Faces", "before": 1, "after": 2, "zone": "side"},
    {
        "kind": "change",
        "name": "Kozilek, the Great Distortion",
        "before": 15,
        "after": 14,
        "zone": "side",
        "companion_card": True,
    },
    {"kind": "category", "name": "Counterspell", "before": "Main", "after": "Maybeboard", "leaves": 1},
]

SQUEEZED = r"""() => { const out = [];
  const vis = e => e.getClientRects().length > 0 && getComputedStyle(e).visibility !== 'hidden';
  const lines = k => { const g = document.createRange(), t = []; g.selectNodeContents(k);
    for (const q of g.getClientRects()) { const m = (q.top + q.bottom) / 2;
      if (q.width >= 1 && !t.some(x => Math.abs(x - m) < q.height * .6)) t.push(m); }
    return t.length; };
  for (const k of document.querySelectorAll('body *')) {
    if (!vis(k) || k.closest('button:not(.tile), svg, .badge, .pill')) continue;
    const cs = getComputedStyle(k), t = (k.innerText || '').trim();
    if (t.length < 8 || /^(inline|contents)$/.test(cs.display) || /onerror=|x{30}/.test(t)) continue;
    if ([...k.children].some(c => vis(c) && c.textContent && /^(block|flex|grid)/.test(getComputedStyle(c).display))) continue;
    const words = t.split(/\s+/).length, n = lines(k), kr = k.getBoundingClientRect();
    if (n < 3 || words / n > 2) continue;
    let hit = null, row = 0;
    for (let a = k, up = 0; !hit && up < 4 && a.parentElement; up++, a = a.parentElement)
      hit = [...a.parentElement.children].find(o => { if (o === a || !vis(o)) return false;
        const q = o.getBoundingClientRect();
        return q.width > 8 && Math.min(q.bottom, kr.bottom) - Math.max(q.top, kr.top) > (o.matches('.tile') ? -1e5 : 8) &&
          (q.right <= kr.left + 1 || q.left >= kr.right - 1); });
    if (hit) { const p = k.closest('li, .row, .tile, .card') || k.parentElement, c = getComputedStyle(p);
      row = p.clientWidth - parseFloat(c.paddingLeft) - parseFloat(c.paddingRight); }
    if (hit && (!k.closest('.name') || Math.ceil(n * kr.width / row - .05) < n)) out.push(words + ' words on ' + n + ' lines in ' + Math.round(kr.width) + ' px: ' + t.slice(0, 50));
  }
  return out; }"""
CUT = r"""() => { const out = [];
  for (const li of document.querySelectorAll('ul.changes li:not(.group), .row')) { const box = li.getBoundingClientRect();
    for (const e of li.querySelectorAll('*')) if (e.clientWidth && getComputedStyle(e).overflowX !== 'visible' &&
      e.scrollWidth > e.clientWidth + 1 && !e.closest('.sugg, svg, .sr-only')) out.push('clipped: ' + e.textContent);
    const w = document.createTreeWalker(li, NodeFilter.SHOW_TEXT);
    for (let t = w.nextNode(); t; t = w.nextNode()) {
      if (/onerror=|x{30}/.test(t.nodeValue) || t.parentElement.closest('.sugg, svg, .sr-only')) continue;
      const own = getComputedStyle(li), room = li.clientWidth - Math.max(20, parseFloat(own.paddingLeft) + parseFloat(own.paddingRight));
      for (const m of t.nodeValue.matchAll(/[^ \u00a0]+/g)) { const g = document.createRange();
        g.setStart(t, m.index); g.setEnd(t, m.index + m[0].length);
        const rs = [...g.getClientRects()].filter(q => q.width > 0);
        if (rs.some(q => q.right > box.right - 1)) out.push('past the row: ' + m[0]);
        if (rs.length > 1 && rs.reduce((a, q) => a + q.width, 0) < room) out.push('broken inside: ' + m[0]); } } }
  return out; }"""
COUNT_SPLIT = r"""() => [...document.querySelectorAll('ul.changes li')].flatMap(li => { const out = [];
  const w = document.createTreeWalker(li, NodeFilter.SHOW_TEXT);
  for (let t = w.nextNode(); t; t = w.nextNode()) { const m = t.nodeValue.match(/\d+\s→\s\d+/); if (!m) continue;
    const g = document.createRange(); g.setStart(t, m.index); g.setEnd(t, m.index + m[0].length);
    if (new Set([...g.getClientRects()].map(q => Math.round(q.top))).size > 1) out.push('count on two lines: ' + m[0]); }
  return out; })"""
PICTURES = """() => [...document.querySelectorAll('.tile img, .tile .ph')].map(e => {
  const r = e.getBoundingClientRect(); return [r.width, r.height]; })"""
BUTTONS = """() => { const a = document.getElementById('actions'), box = a.getBoundingClientRect();
  return {left: box.left, right: box.right, kids: [...a.children].map(e => { const r = e.getBoundingClientRect(),
    g = document.createRange(), s = getComputedStyle(e); g.selectNodeContents(e);
    return {text: e.innerText.replace(/\\s+/g, ' '), left: r.left, right: r.right, top: r.top, bottom: r.bottom,
      need: g.getBoundingClientRect().width + 2 * (parseFloat(s.paddingLeft) + parseFloat(s.borderLeftWidth))}; })}; }"""


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright

    exe = pb._chromium_or_skip()
    with sync_playwright() as p:
        b = _launch(p, exe)
        yield b
        b.close()


def _cases() -> dict[str, tuple]:
    out = {c[0]: c for c in C.cases()}

    def pictures(card):
        card.locator("#viewbtn").click()
        card.locator(".tile").first.wait_for()

    def every_row(card):
        card.locator("#more").click()
        card.locator("#more").wait_for(state="detached")

    def picked(card):
        card.locator(".picbtn").first.click()
        card.locator("#detail:not(.hidden)").wait_for()

    real = copy.deepcopy(out["proposal"])
    real[2]["structuredContent"]["rows"] = copy.deepcopy(ROWS)
    back = copy.deepcopy(real)
    back[2]["structuredContent"]["rows"] = [r for r in ROWS if r["kind"] != "add"][::-1]
    long = copy.deepcopy(out["picker"])
    for row in long[2]["_meta"]["mtg/card"]["rows"]:
        row["suggestions"] = ["Aesi, Tyrant of Gyre Strait" for _ in row["suggestions"]]
    for case in (real, back):
        case[2]["structuredContent"]["card_summary"] = card_summary(case[2]["structuredContent"])
    out["proposal-rows"] = (*real[:5], every_row)
    out["proposal-rows-back"] = (*back[:5], every_row)
    out["deck-pictures"] = (*out["deck"][:5], pictures)
    out["picker-long"] = long
    out["picker-detail"] = (*out["picker"][:5], picked)
    return out


def _show(browser, key: str, display: M.Display, text: int, font: str, case: tuple | None = None):
    kw = display.context()
    kw["viewport"] = {"width": display.width + 16, "height": display.height}
    ctx = browser.new_context(**kw)
    page = ctx.new_page()
    _, name, result, ready, routes, then = case or _cases()[key]
    card = C._open(page, "", name, result, routes, display.width, "light")
    card.locator(ready).first.wait_for(timeout=15_000)
    inner = page.frames[1]
    settled(inner)
    if then:
        then(card)
    if font:
        inner.evaluate("f => document.documentElement.style.setProperty('--font-sans', f)", font)
    if text != 1:
        inner.evaluate(M.TEXT_SCALE, text)
    frame(inner)
    settled(inner)
    C._follow(page)
    frame(inner)
    return ctx, page, inner


def _reads(inner) -> list[str]:
    got = inner.evaluate(
        "() => [...document.querySelectorAll('ul.changes li:not(.group):not(.more-row)')].map(l => l.innerText)"
    )
    return [" ".join(t.replace("\xa0", " ").replace("\u200b", "").split()) for t in got]


def test_a_count_change_reads_as_the_pages_row_line_does(browser) -> None:
    from mtg_gateway.decks import row_line

    case = (*_cases()["proposal-rows"][:5], None)
    counts = [r for r in ROWS if r["kind"] != "category"]
    for at in range(0, len(counts), 3):
        some = copy.deepcopy(case)
        some[2]["structuredContent"]["rows"] = counts[at : at + 3]
        ctx, _, inner = _show(browser, "", M.DISPLAYS[0], 1, "", some)
        want = [
            row_line(r).replace(
                f" ({r.get('before')} -> {r.get('after')})", f" {r.get('before')} → {r.get('after')}"
            )
            for r in counts[at : at + 3]
        ]
        assert sorted(_reads(inner)) == sorted(want)
        ctx.close()


@pytest.mark.parametrize("font", FONTS)
def test_a_count_that_does_not_change_reads_without_add_or_remove(browser, font: str) -> None:
    case = copy.deepcopy((*_cases()["proposal-rows"][:5], None))
    case[2]["structuredContent"]["rows"] = [
        {"kind": "change", "name": "Jegantha", "before": 1, "after": 1, "companion_card": True},
        {"kind": "change", "name": "Yorion, Sky Nomad", "before": 2, "after": 2, "zone": "side"},
    ]
    for d in M.DISPLAYS[:3]:
        for text in (1, 2):
            ctx, _, inner = _show(browser, "", d, text, font, case)
            assert _reads(inner) == [
                "1 → 1 Jegantha (the deck's companion)",
                "2 → 2 Yorion, Sky Nomad (maybeboard/sideboard)",
            ]
            assert inner.evaluate(CUT) == [], (d.key, text)
            ctx.close()


PLACED = r"""() => { const out = [], w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let t = w.nextNode(); t; t = w.nextNode()) { const p = t.parentElement, g = document.createRange();
    if (!t.nodeValue.trim() || p.closest('script, style, svg, .sr-only')) continue;
    g.selectNodeContents(t); const rs = [...g.getClientRects()].filter(q => q.width > 0); if (!rs.length) continue;
    out.push([t.nodeValue.replace(/\s+/g, ' ').replace(/in \d+ min/, 'in N min').trim(), Math.round(rs[0].left),
      new Set(rs.map(q => Math.round(q.top))).size, !!p.closest('.row.wordy')]); }
  return out; }"""
SIZED = sized("px => { document.documentElement.style.fontSize = px + 'px'; }")
LONG_NAMES = [
    "Asmoranomardicadaistinaculdacar",
    "Kozilek, the Great Distortion",
    "Curse of the Swine Transmogrify",
    "Phyrexian Dreadnought",
]
RENAME = """names => document.querySelectorAll('.name').forEach((e, i) => { let last;
  const w = document.createTreeWalker(e, NodeFilter.SHOW_TEXT);
  for (let t = w.nextNode(); t; t = w.nextNode()) if (t.nodeValue.trim() && !t.parentElement.closest('.pill')) last = t;
  if (last) last.replaceWith(last.nodeValue.replace(/^(\\s*\\d*×?\\s*).*$/s, (m, a) => a + names[i % names.length])); })"""


@pytest.mark.parametrize("font", FONTS)
@pytest.mark.parametrize(
    ("key", "tall"),
    [("deck", 0), ("deck", 2600), ("printings", 1400), ("picker", 0), ("proposal-rows", 0)],
)
def test_an_open_card_looks_the_same_whatever_its_text_size_was_before(
    browser, key: str, tall: int, font: str
) -> None:
    case = (*_cases()[key][:5], None)

    def sized_card(px: int, width: int):
        ctx, page, inner = _show(browser, "", M.DISPLAYS[0], 1, font, case)
        if tall:
            page.evaluate("h => { document.getElementById('f').style.height = h + 'px'; }", tall)
            inner.evaluate("() => document.documentElement.setAttribute('data-display', 'fullscreen')")
        resized(page, inner, px, width)
        inner.evaluate(RENAME, LONG_NAMES)
        rest(inner)
        return ctx, page, inner

    def resized(page, inner, px: int, width: int) -> None:
        page.evaluate("w => { document.getElementById('f').style.width = w + 'px'; }", width)
        inner.evaluate(SIZED, px)
        rest(inner)

    def rest(inner) -> None:
        for _ in range(6):
            frame(inner)
        settled(inner)

    fresh = {}
    looks = [(px, w) for w in (360, 412, 673) for px in (16, 20, 24, 28, 32)]
    for px, w in looks:
        ctx, _, inner = sized_card(px, w)
        fresh[px, w] = inner.evaluate(PLACED)
        ctx.close()
    ctx, page, inner = sized_card(16, 360)
    bad = []
    for px, w in [
        (32, 360),
        (24, 360),
        (16, 360),
        (28, 360),
        (32, 412),
        (20, 412),
        (28, 412),
        (16, 412),
        (32, 360),
        (20, 360),
        (24, 412),
        (32, 673),
        (16, 673),
        (28, 673),
        (20, 360),
    ]:
        resized(page, inner, px, w)
        got = inner.evaluate(PLACED)
        bad += [(px, w, a, b) for a, b in zip(fresh[px, w], got, strict=True) if a != b]
    ctx.close()
    assert bad == []


@pytest.mark.parametrize("font", FONTS)
@pytest.mark.parametrize(
    "key", ["proposal-rows", "proposal-rows-back", "compare", "waiting", "deck", "picker"]
)
def test_a_long_word_stays_whole_at_every_text_size(browser, key: str, font: str) -> None:
    whole = r"""() => [...document.querySelectorAll('.name')].flatMap(e => {
      const li = e.closest('li, .row'), s = getComputedStyle(li), w = document.createTreeWalker(e, NodeFilter.SHOW_TEXT), out = [];
      const room = li.clientWidth - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight);
      for (let t = w.nextNode(); t; t = w.nextNode()) for (const m of t.nodeValue.matchAll(/[^\s]+/g)) {
        const g = document.createRange(); g.setStart(t, m.index); g.setEnd(t, m.index + m[0].length);
        const rs = [...g.getClientRects()].filter(q => q.width > 0);
        if (rs.length > 1 && !/[-/]/.test(m[0]) && rs.reduce((n, q) => n + q.width, 0) < room - 1) out.push(m[0]); }
      return out; })"""
    over = """() => [...document.querySelectorAll('li, .row')].flatMap(li => { const t = document.createTreeWalker(li, NodeFilter.SHOW_TEXT);
      const parts = [...li.querySelectorAll('img, .ph')].map(e => ['picture', e.getBoundingClientRect()]);
      for (let n = t.nextNode(); n; n = t.nextNode()) { const g = document.createRange(); g.selectNodeContents(n);
        for (const q of g.getClientRects()) parts.push([n.nodeValue.trim().slice(0, 30), q]); }
      return parts.flatMap(([a, p], i) => parts.slice(i + 1).filter(([, q]) => Math.min(p.right, q.right) - Math.max(p.left, q.left) > 2 &&
        Math.min(p.bottom, q.bottom) - Math.max(p.top, q.top) > 4).map(([b]) => [a, b])); })"""
    ctx, page, inner = _show(browser, "", M.DISPLAYS[0], 1, font, (*_cases()[key][:5], None))
    inner.evaluate(RENAME, ["Asmoranomardicadaistinaculdacar", "Transcendental Reconnaissance"])
    bad = []
    for width in (320, 360, 412, 600, 673):
        page.evaluate("w => { document.getElementById('f').style.width = w + 'px'; }", width)
        for px in (16, 18, 20, 24, 28, 32):
            inner.evaluate(SIZED, px)
            for _ in range(5):
                frame(inner)
            bad += [(width, px, word) for word in inner.evaluate(whole)]
            bad += [(width, px, "over", *hit) for hit in inner.evaluate(over)]
            if inner.evaluate("document.documentElement.scrollWidth - innerWidth") > 0:
                bad.append((width, px, "scrolls sideways"))
    ctx.close()
    assert bad == []


@pytest.mark.parametrize("key", list(_cases()))
def test_a_card_never_scrolls_inside_the_frame_that_fits_it(browser, key: str) -> None:
    ctx, page, inner = _show(browser, key, M.DISPLAYS[0], 1, "")
    bad = []
    for px in (16, 24, 32):
        inner.evaluate(SIZED, px)
        for _ in range(4):
            frame(inner)
        tall = inner.evaluate("() => Math.ceil(document.body.getBoundingClientRect().height)")
        page.evaluate("h => { document.getElementById('f').style.height = h + 'px'; }", tall)
        frame(inner)
        got = inner.evaluate(
            "() => [document.documentElement.scrollHeight - innerHeight, document.body.offsetHeight]"
        )
        if got[0] > 1 and got[1] <= tall:
            bad.append((px, got[0]))
    ctx.close()
    assert bad == []


PILLS = """n => document.querySelectorAll('.name .pill').forEach(e => { let last;
  const w = document.createTreeWalker(e, NodeFilter.SHOW_TEXT);
  for (let t = w.nextNode(); t; t = w.nextNode()) if (t.nodeValue.trim()) last = t;
  last.replaceWith('not recognized at all here today'.slice(0, n)); })"""
PILL_FAULTS = """() => [...document.querySelectorAll('.name .pill')].flatMap(e => { const n = e.closest('.name'),
  r = n.parentElement.parentElement, was = r.classList.contains('wordy'), t = document.createRange(), out = [];
  t.selectNodeContents(e);
  const s = getComputedStyle(e), end = e.getBoundingClientRect().right - parseFloat(s.paddingRight);
  const cut = t.getBoundingClientRect().right > end + 1, look = getComputedStyle(r);
  e.style.maxWidth = 'none'; const long = e.getBoundingClientRect().width; e.style.maxWidth = '';
  if (cut && long + parseFloat(s.marginLeft) <= r.clientWidth - parseFloat(look.paddingLeft) - parseFloat(look.paddingRight)) out.push('cut');
  if (!was) return out;
  const words = [...n.childNodes].filter(c => c !== e && c.textContent.trim());
  r.classList.remove('wordy'); e.style.maxWidth = 'none';
  const need = e.getBoundingClientRect().width + parseFloat(s.marginLeft), room = n.getBoundingClientRect().width;
  const whole = words.every(c => { const g = document.createRange(); g.selectNodeContents(c);
    return [...g.getClientRects()].every(q => q.width <= room) && !/\\S{12}/.test(c.textContent); });
  const list = [...r.parentElement.children].filter(c => c.classList.contains('row'));
  list.forEach(c => c.classList.remove('wordy')); document.documentElement.classList.add('wordlong');
  const other = list.some(c => { const m = c.querySelector(':scope > * > .name');
    return m && m !== n && m.scrollWidth > m.clientWidth + .1; });
  document.documentElement.classList.remove('wordlong'); list.forEach(c => c.classList.add('wordy')); e.style.maxWidth = '';
  if (whole && need <= room && !other) out.push('moved though it fits');
  return out; })"""


@pytest.mark.parametrize("key", ["picker", "scan"])
@pytest.mark.parametrize("px", [16, 20, 24, 28, 32])
def test_a_label_beside_a_name_is_whole_and_moves_its_row_only_when_it_must(
    browser, key: str, px: int
) -> None:
    ctx, page, inner = _show(browser, key, M.DISPLAYS[0], 1, "")
    inner.evaluate(SIZED, px)
    bad = []
    for width in (320, 360):
        page.evaluate("w => { document.getElementById('f').style.width = w + 'px'; }", width)
        for letters in range(4, 29, 2):
            inner.evaluate(PILLS, letters)
            for _ in range(4):
                frame(inner)
            bad += [(width, letters, fault) for fault in inner.evaluate(PILL_FAULTS)]
    ctx.close()
    assert bad == []


WHOLE_NAME = """name => { const e = document.querySelector('.row > * > .name'), g = document.createRange();
  e.textContent = name; g.selectNodeContents(e); return new Promise(done => requestAnimationFrame(() => requestAnimationFrame(() =>
    done({parts: g.getClientRects().length, moved: e.closest('.row').classList.contains('wordy')})))); }"""


def test_a_word_a_fraction_too_wide_for_its_place_moves_down_whole(browser) -> None:
    ctx, page, inner = _show(browser, "decklist", M.DISPLAYS[0], 1, "Lato", _cases()["decklist"])
    page.evaluate("() => { document.getElementById('f').style.width = '360px'; }")
    seen = []
    for step in range(60):
        inner.evaluate(SIZED, 28 + step / 10)
        for _ in range(3):
            frame(inner)
        seen.append(inner.evaluate(WHOLE_NAME, "Transubstantiation"))
    ctx.close()
    assert {row["moved"] for row in seen} == {True, False}
    assert [step for step, row in enumerate(seen) if row["parts"] > 1] == []


def test_a_word_wider_than_its_whole_row_does_not_move_the_name(browser) -> None:
    ctx, _, inner = _show(browser, "decklist", M.DISPLAYS[0], 1, "Lato", _cases()["decklist"])
    long = inner.evaluate(WHOLE_NAME, "W" * 80)
    both = inner.evaluate(WHOLE_NAME, "W" * 80 + " " + "W" * 16)
    ctx.close()
    assert long["parts"] > 1 and not long["moved"], long
    assert both["moved"], both


def test_a_place_note_stays_inside_the_list_at_double_text(browser) -> None:
    ctx, page, inner = _show(browser, "proposal-rows", M.DISPLAYS[0], 1, "")
    page.evaluate("() => { document.getElementById('f').style.width = '320px'; }")
    inner.evaluate(SIZED, 32)
    for _ in range(4):
        frame(inner)
    got = inner.evaluate(
        """() => { const list = document.querySelector('ul.changes').getBoundingClientRect();
        return [...document.querySelectorAll('ul.changes .sub')].flatMap(e => { const g = document.createRange();
          g.selectNodeContents(e); return [...g.getClientRects()].filter(q => q.right > list.right + 0.5).map(() => e.textContent); }); }"""
    )
    ctx.close()
    assert got == []


def test_the_count_of_a_compared_card_ends_its_row_at_every_text_size(browser) -> None:
    ctx, page, inner = _show(browser, "compare", M.DISPLAYS[0], 1, "")
    inner.evaluate(RENAME, LONG_NAMES)
    seen, bad = 0, []
    for width in (320, 360, 412):
        page.evaluate("w => { document.getElementById('f').style.width = w + 'px'; }", width)
        for px in (16, 20, 24, 32):
            inner.evaluate(SIZED, px)
            for _ in range(4):
                frame(inner)
            gaps = inner.evaluate(
                """() => [...document.querySelectorAll('.row.plain > .qty')].map(e => { const r = e.parentElement,
                g = document.createRange(); g.selectNodeContents(e);
                return r.getBoundingClientRect().right - parseFloat(getComputedStyle(r).paddingRight) - g.getBoundingClientRect().right; })"""
            )
            seen += len(gaps)
            bad += [(width, px, round(gap, 1)) for gap in gaps if abs(gap) > 1.5]
    ctx.close()
    assert seen and bad == []


def _row_faults(got: dict, display: str, text: int) -> list[str]:
    kids = got["kids"]
    if sorted(k["text"] for k in kids) != ["Apply", "Open in the app or browser", "Reject"]:
        return ["the card has other buttons"]
    rows = [[k for k in kids if abs(k["top"] - top) <= 1] for top in sorted({round(k["top"]) for k in kids})]
    bad = []
    if [k["text"] for k in rows[0]][-1] != "Apply" or abs(rows[0][-1]["right"] - got["right"]) > 1:
        bad.append("Apply does not end the first row at the right")
    wide = [k["right"] - k["left"] for k in kids]
    fits = 3 * max(k["need"] for k in kids) + 20 <= got["right"] - got["left"]
    if display in WIDE and fits and len(rows) > 1:
        bad.append("the three do not share one row")
    if len(rows) == 1 and (
        max(wide) - min(wide) > 1.5
        or [k["text"] for k in kids] != ["Open in the app or browser", "Reject", "Apply"]
    ):
        bad.append("the row is uneven or in another order")
    if len(rows) > 1 and [[k["text"] for k in r] for r in rows] not in (
        [["Reject", "Apply"], ["Open in the app or browser"]],
        [["Apply"], ["Reject"], ["Open in the app or browser"]],
    ):
        bad.append("the rows are in another order")
    if len(rows) > 1 and any(
        abs(r[0]["left"] - got["left"]) > 1 or abs(r[-1]["right"] - got["right"]) > 1 for r in rows
    ):
        bad.append("a row is not filled")
    return bad


def test_the_row_check_sees_a_link_planted_on_a_row_of_its_own(browser) -> None:
    ctx, _, inner = _show(browser, "proposal", next(d for d in M.DISPLAYS if d.key == "laptop"), 1, "")
    assert _row_faults(inner.evaluate(BUTTONS), "laptop", 1) == []
    inner.evaluate(
        "() => { document.querySelector('#actions .open').style.marginLeft = "
        "(document.getElementById('actions').clientWidth - 260) + 'px'; }"
    )
    assert _row_faults(inner.evaluate(BUTTONS), "laptop", 1) == [
        "Apply does not end the first row at the right",
        "the three do not share one row",
        "the rows are in another order",
        "a row is not filled",
    ]
    ctx.close()


@pytest.mark.parametrize("font", FONTS)
def test_the_open_link_shares_the_row_of_reject_and_apply(browser, font: str) -> None:
    bad = []
    for d in M.DISPLAYS:
        for text in (1, 2):
            ctx, _, inner = _show(browser, "proposal", d, text, font)
            got = inner.evaluate(BUTTONS)
            ctx.close()
            bad += [((d.key, text), why) for why in _row_faults(got, d.key, text)]
    assert bad == []


def test_the_open_link_stays_when_the_card_has_nothing_left_to_decide(browser) -> None:
    ctx, page, inner = _show(browser, "proposal", M.DISPLAYS[0], 1, "")
    for state in ("rejected", "expired", "applied"):
        gone = copy.deepcopy(_cases()["proposal"][2])
        gone["structuredContent"]["state"] = state
        gone.pop("_meta")
        page.evaluate(
            "r => document.getElementById('f').contentWindow.postMessage("
            "{jsonrpc: '2.0', method: 'ui/notifications/tool-result', params: r}, '*')",
            gone,
        )
        poll(page, lambda: inner.locator("#approve").count() == 0)
        assert inner.locator("a.link:visible", has_text="Open in the app or browser").count() == 1, state
    ctx.close()


@pytest.mark.parametrize("font", FONTS)
def test_no_text_of_a_card_is_squeezed_and_pictures_keep_their_size(browser, font: str) -> None:
    bad = []
    keys = (
        "printings",
        "deck",
        "deck-pictures",
        "picker",
        "picker-long",
        "decklist",
        "search",
        "scan",
        "compare",
        "waiting",
        "stats",
        "proposal-rows",
        "proposal-rows-back",
    )
    cases = _cases()
    for d in [d for d in M.DISPLAYS if d.key in ("phone", "app", "fold-600", "fold-884", "laptop")]:
        for key in keys:
            sizes = {}
            for text in (1, 2):
                ctx, _, inner = _show(browser, key, d, text, font, cases[key])
                bad += [
                    (key, d.key, text, hit)
                    for hit in inner.evaluate(SQUEEZED) + inner.evaluate(CUT) + inner.evaluate(COUNT_SPLIT)
                ]
                sizes[text] = inner.evaluate(PICTURES)
                ctx.close()
            assert len(sizes[1]) == len(sizes[2])
            for a, b in zip(sizes[1], sizes[2], strict=True):
                if abs(a[0] - b[0]) > 1 or abs(a[1] - b[1]) > 1:
                    bad.append((key, d.key, "picture", a, b))
    assert bad == []


def test_the_squeezed_check_sees_a_planted_column_and_not_its_control(browser) -> None:
    ctx, _, inner = _show(browser, "scan", M.DISPLAYS[0], 1, "")
    plant = """w => { document.body.innerHTML = '<div style="display:flex;font:16px/1.4 sans-serif">' +
      '<i style="flex:none;width:40px;height:90px"></i><p style="margin:0;width:' + w + 'px">Legendary Creature enchantment</p></div>'; }"""
    inner.evaluate(plant, 100)
    assert len(inner.evaluate(SQUEEZED)) == 1
    inner.evaluate(plant, 280)
    assert inner.evaluate(SQUEEZED) == []
    ctx.close()


def test_the_cut_check_sees_a_clipped_count_and_not_its_control(browser) -> None:
    ctx, _, inner = _show(browser, "proposal-rows", next(d for d in M.DISPLAYS if d.key == "laptop"), 1, "")
    assert inner.evaluate(CUT) == []
    inner.evaluate(
        "() => { const q = [...document.querySelectorAll('ul.changes .qty')].find(e => e.textContent.includes('→'));"
        " q.style.cssText = 'white-space:nowrap;max-width:1.6em;overflow:hidden'; }"
    )
    assert any(hit.startswith("clipped: ") for hit in inner.evaluate(CUT))
    ctx.close()


@pytest.mark.parametrize("font", (*FONTS, ""))
def test_an_opened_cards_picture_keeps_its_size_and_its_way_back_stays_inside(browser, font: str) -> None:
    look = """() => { const d = document.getElementById('detail'), b = document.getElementById('back');
      const q = d.querySelector('img.big').getBoundingClientRect(), r = b && b.getBoundingClientRect();
      const box = b && b.parentElement.getBoundingClientRect(), page = document.documentElement;
      return {picture: [q.width, q.height], out: !!b && r.right > box.right + .5, wide: page.scrollWidth - page.clientWidth}; }"""
    bad = []
    cases = _cases()
    for d in M.DISPLAYS:
        for key in ("picker-detail", "printings-chosen", "deck-detail"):
            seen = {}
            for text in (1, 2):
                ctx, _, inner = _show(browser, key, d, text, font, cases[key])
                seen[text] = inner.evaluate(look)
                ctx.close()
                if seen[text]["out"] or seen[text]["wide"] > 1:
                    bad.append((key, d.key, text, "past the side", seen[text]))
            if any(abs(a - b) > 1 for a, b in zip(seen[1]["picture"], seen[2]["picture"], strict=True)):
                bad.append((key, d.key, "picture", seen[1]["picture"], seen[2]["picture"]))
    assert bad == []


@pytest.mark.parametrize("font", FONTS)
def test_a_one_word_name_is_never_broken_while_its_row_has_room(browser, font: str) -> None:
    long = "Asmoranomardicadaistinaculdacar"
    cases = _cases()
    plain = copy.deepcopy(cases["proposal"])
    plain[2]["structuredContent"]["rows"] = [
        {"kind": "add", "name": long, "qty": 1},
        {"kind": "change", "name": long, "before": 15, "after": 14},
    ]
    cases["proposal-long"] = plain
    bad = []
    for d in M.DISPLAYS:
        for key in ("picker", "scan", "decklist", "deck", "proposal-long"):
            for text in (1, 2):
                ctx, _, inner = _show(browser, key, d, text, font, cases[key])
                if key != "proposal-long":
                    inner.evaluate(
                        "n => { document.querySelector('.row > * > .name').textContent = n; }", long
                    )
                    frame(inner)
                    settled(inner)
                bad += [(key, d.key, text, hit) for hit in inner.evaluate(CUT)]
                ctx.close()
    assert bad == []


def test_the_review_pages_rows_give_their_words_the_room(browser) -> None:
    from mtg_gateway import pages, theme

    rows = [*ROWS, {"kind": "finish", "name": "Opt", "before": "Normal", "after": "Foil"}]
    long = "Asmoranomardicadaistinaculdacar"
    rows += [
        {"kind": "add", "name": long, "qty": 1},
        {"kind": "change", "name": long, "before": 15, "after": 14},
    ]
    rows += [{"kind": "commander", "before": "Opt", "after": long, "stays": long}]
    rows += [{"kind": "commander", "before": long, "after": long}]
    rows += [{"kind": "finish", "name": long, "before": "Normal", "after": "Foil"}]
    items = pages._change_rows(rows, "")[0]
    bad = []
    for d in M.DISPLAYS:
        for text in (1, 2):
            page = browser.new_page(viewport={"width": d.width, "height": d.height})
            page.set_content(
                "<!doctype html><html lang='en' data-theme='light'>"
                "<meta name='viewport' content='width=device-width'>"
                f"<style>{theme.CSS}</style><body><main><section class='panel'>"
                f"<ul class='changes'>{items}</ul></section></main>"
            )
            if text != 1:
                page.evaluate(M.TEXT_SCALE, text)
            frame(page)
            bad += [(d.key, text, hit) for hit in page.evaluate(SQUEEZED) + page.evaluate(CUT)]
            if page.evaluate("document.documentElement.scrollWidth - innerWidth") > 0:
                bad.append((d.key, text, "scrolls sideways"))
            page.close()
    assert bad == []


@pytest.mark.parametrize("font", FONTS)
def test_the_close_button_of_an_opened_card_covers_no_word_of_its_title(browser, font: str) -> None:
    look = """n => { const h = document.getElementById('dname'); if (n) h.textContent = n;
      const b = document.getElementById('close').getBoundingClientRect(), g = document.createRange();
      g.selectNodeContents(h);
      return [...g.getClientRects()].filter(q => q.width > 1 && Math.min(q.right, b.right) - Math.max(q.left, b.left) > 1 &&
        Math.min(q.bottom, b.bottom) - Math.max(q.top, b.top) > 1).map(q => Math.round(q.right - b.left)); }"""
    bad = []
    case = _cases()["deck-detail"]
    for d in M.DISPLAYS:
        for text in (1, 2):
            ctx, _, inner = _show(browser, "deck-detail", d, text, font, case)
            for name in ("", "1× Aesi, Tyrant of Gyre Strait and the Great Distortion of a Thousand Faces"):
                bad += [(d.key, text, name, hit) for hit in inner.evaluate(look, name)]
            ctx.close()
    assert bad == []


ONLY = """() => { const vis = e => e.getClientRects().length > 0, out = [];
  const at = e => { const r = e.getBoundingClientRect(); return [r.left, r.right, r.top, r.bottom]; };
  const need = e => { const c = e.cloneNode(true); c.style.cssText = 'position:absolute;flex:none;width:max-content;font-size:' + getComputedStyle(e).fontSize;
    e.parentElement.append(c); const w = c.getBoundingClientRect().width; c.remove(); return w; };
  for (const box of document.querySelectorAll('.box, .card')) { if (!vis(box)) continue;
    const own = e => vis(e) && e.closest('.box, .card') === box;
    const all = [...box.querySelectorAll('.actions > :is(a, button)')].filter(own);
    if (all.length !== 1) { out.push({many: all.length}); continue; }
    const b = all[0], w = document.createTreeWalker(box, NodeFilter.SHOW_TEXT), under = [];
    for (let t = w.nextNode(); t; t = w.nextNode()) { const g = document.createRange(); g.selectNodeContents(t);
      if (t.nodeValue.trim() && !b.contains(t) && [...g.getClientRects()].some(q => q.width > 1 && q.bottom > at(b)[2] + 1)) under.push(t.nodeValue.trim().slice(0, 40)); }
    out.push({text: b.innerText, at: at(b), row: at(b.parentElement), need: need(b), under}); }
  return out; }"""
ONE_BUTTON = {
    "pending, applied by the assistant": {"assistant_may_apply": True},
    "writes off": {"writes_enabled": False},
    "applying": {"state": "applying"},
    "applied": {"state": "applied", "snapshot_id": None},
    "rejected": {"state": "rejected"},
    "expired": {"state": "expired"},
    "withdrawn": {"state": "withdrawn"},
    "failed": {"state": "failed"},
    "replaced": {"state": "replaced", "replace_note": "A newer change took its place."},
}
ALSO = {
    "deck_waiting": {
        "earlier": 1,
        "same_app": 2,
        "this_app": "Claude",
        "review_all_url": "https://mtg.test/p",
    }
}


def _one_button_cases() -> dict[str, tuple]:
    out = {}
    for name, change in {**ONE_BUTTON, "a box in the card": ALSO}.items():
        out[name] = copy.deepcopy(_cases()["proposal"])
        out[name][2]["structuredContent"].update(change)
        if change is not ALSO:
            out[name][2].pop("_meta")
    out["account"] = _cases()["account"]
    return out


def _off_the_corner(box: dict) -> list[str]:
    (left, right, *_), (row_left, row_right, *_), bad = box["at"], box["row"], []
    if abs(right - row_right) > 1:
        bad.append("does not end at the right")
    if right - left > box["need"] + 1:
        bad.append("is stretched")
    if right - left < min(box["need"], row_right - row_left) - 1:
        bad.append("is squeezed")
    if box["under"]:
        bad.append(f"has text beside or under it: {box['under']}")
    return bad


@pytest.mark.parametrize("font", FONTS)
@pytest.mark.parametrize("state", [*ONE_BUTTON, "a box in the card", "account"])
def test_a_boxs_only_button_sits_at_its_bottom_right(browser, state: str, font: str) -> None:
    case, bad = _one_button_cases()[state], []
    for d in M.DISPLAYS:
        for text in (1, 2):
            ctx, _, inner = _show(browser, state, d, text, font, case)
            boxes = [b for b in inner.evaluate(ONLY) if "at" in b]
            ctx.close()
            assert len(boxes) == 1, (state, d.key, text, boxes)
            bad += [(d.key, text, boxes[0]["text"], why) for why in _off_the_corner(boxes[0])]
    assert bad == []


def test_the_corner_check_sees_a_button_in_the_middle_and_a_stretched_one(browser) -> None:
    ctx, _, inner = _show(browser, "", M.DISPLAYS[0], 1, "", _one_button_cases()["rejected"])
    link = "document.querySelector('#open-row > a').style.cssText = "
    seen = []
    for css in ("", "margin:0 auto", "flex:1 1 auto", "width:60px;flex:none"):
        inner.evaluate(f"() => {{ {link}'{css}'; }}")
        seen.append(_off_the_corner(next(b for b in inner.evaluate(ONLY) if "at" in b)))
    inner.evaluate(f"() => {{ {link}''; document.getElementById('card').append('More words'); }}")
    seen.append(_off_the_corner(next(b for b in inner.evaluate(ONLY) if "at" in b)))
    ctx.close()
    assert [bool(s) for s in seen] == [False, True, True, True, True], seen


DRAWN = """() => { const size = {}, words = [];
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let t = w.nextNode(); t; t = w.nextNode()) { const e = t.parentElement;
    if (!t.nodeValue.trim() || e.closest('script, style') || getComputedStyle(e).visibility === 'hidden') continue;
    const g = document.createRange(); g.selectNodeContents(t);
    if (![...g.getClientRects()].some(q => q.width > 1 && q.height > 1)) continue;
    e.dataset.k = e.dataset.k || (window.seenText = (window.seenText || 0) + 1);
    size[e.dataset.k] = parseFloat(getComputedStyle(e).fontSize); words.push(t.nodeValue.replace(/[\\s\\u200b\\u2060]/g, '')); }
  const drawn = [...document.querySelectorAll('img, svg, button, a, input, select, textarea')].filter(e => e.getClientRects().length);
  return {size, words: words.sort().join('|'), pieces: drawn.map(e => e.tagName).sort()}; }"""
DOUBLE = "() => { document.documentElement.style.fontSize = '200%'; }"


def _lost_or_small(one: dict, two: dict) -> list[str]:
    bad = [
        f"text at {two['size'].get(k, 0)} px, {v} before"
        for k, v in one["size"].items()
        if two["size"].get(k, 0) < 1.98 * v
    ]
    if one["words"] != two["words"]:
        bad.append("words went missing or changed")
    if one["pieces"] != two["pieces"]:
        bad.append("a picture, icon or control went missing")
    return bad


@pytest.mark.parametrize("display", ["phone", "fold-600", "laptop"])
def test_a_card_keeps_everything_and_doubles_its_text_at_200(browser, display: str) -> None:
    d, bad = next(d for d in M.DISPLAYS if d.key == display), []
    for key, case in _cases().items():
        ctx, page, inner = _show(browser, key, d, 1, "Lato", case)
        one = inner.evaluate(DRAWN)
        inner.evaluate(sized(DOUBLE))
        frame(inner)
        settled(inner)
        C._follow(page)
        bad += [(key, why) for why in _lost_or_small(one, inner.evaluate(DRAWN))]
        ctx.close()
    assert bad == []


def test_the_200_check_sees_a_hidden_line_and_text_that_stays_small(browser) -> None:
    ctx, _, inner = _show(browser, "proposal", M.DISPLAYS[0], 1, "Lato")
    one = inner.evaluate(DRAWN)
    inner.evaluate(sized(DOUBLE))
    inner.evaluate("() => { document.getElementById('foot').style.display = 'none'; }")
    hidden = _lost_or_small(one, inner.evaluate(DRAWN))
    inner.evaluate("() => { document.getElementById('foot').style.cssText = 'font-size:14px'; }")
    small = _lost_or_small(one, inner.evaluate(DRAWN))
    ctx.close()
    assert "words went missing or changed" in hidden
    assert len(small) == 1 and small[0].startswith("text at 14 px"), small


ABOVE = """() => { const at = id => document.getElementById(id).getBoundingClientRect(), b = at('viewbtn');
  const shown = ['list', 'grid', 'scroll'].map(at).filter(r => r.height > 0);
  return b.height > 0 && shown.length > 1 && shown.every(r => b.bottom <= r.top + 1); }"""


@pytest.mark.parametrize("view", ["deck", "deck-pictures"])
def test_the_pictures_button_stays_above_the_list_it_changes(browser, view: str) -> None:
    bad = []
    for d in M.DISPLAYS:
        for text in (1, 2):
            ctx, _, inner = _show(browser, view, d, text, FONTS[0])
            if not inner.evaluate(ABOVE):
                bad.append((d.key, text))
            inner.evaluate(
                "() => document.getElementById('scroll').after(document.querySelector('.toolbar'))"
            )
            assert not inner.evaluate(ABOVE)
            ctx.close()
    assert bad == []
