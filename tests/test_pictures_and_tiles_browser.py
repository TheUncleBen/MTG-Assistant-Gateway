from __future__ import annotations

import io
import re

import pytest

from . import picture_sizes as ps
from . import ui_matrix as M
from .test_overflow_sweep_browser import _seed, server  # noqa: F401
from .test_scan_browser import _chromium_path
from .waits import bell_read, open_page, redrawn, resize, settled, sized

pytest.importorskip("playwright")

PICTURE = "https://cards.scryfall.io/normal/front/a/b/ab.jpg"
SCREENS = {d.key: d for d in M.DISPLAYS}
LONG_NAMES = [
    "Asmoranomardicadaistinaculdacar",
    "Okiri, Belligerent Bannerkeeper of the Greatest Grand Army",
    "The Ultimate Nightmare of Wizards of the Coast Customer Service",
    "Barkchannel Pathway // Tidechannel Pathway",
]
CAPSULES = [
    ("/admin", "How to update", ("desktop", "fold-673", "fold-720")),
    ("/history/models#mmopen", "Exact saved data", ("desktop", "laptop", "fold-720", "tablet")),
    ("/collection", "Importing the CSV", ("tablet", "fold-800", "fold-884", "fold-open", "laptop")),
]
TILES = [
    ("/decks", "phone", 284, 2),
    ("/decks", "app", 336, 2),
    ("/decks", "fold-600", 404, 1),
    ("/users/alice", "app", 336, 2),
]

SIDES = r"""(words) => {
  const out = [];
  for (const e of document.querySelectorAll('summary, .ui-cap, .fold-btn, .disc')) {
    if (!e.innerText.replace(/\s+/g, ' ').includes(words)) continue;
    for (let d = e.parentElement; d; d = d.parentElement)
      if (d.tagName === 'DETAILS' && !d.firstElementChild.contains(e)) d.open = true;
    if (!e.getClientRects().length) continue;
    const c = getComputedStyle(e);
    if (c.backgroundColor !== 'rgba(0, 0, 0, 0)')
      out.push([parseFloat(c.paddingLeft), parseFloat(c.paddingRight)]);
  }
  return out;
}"""

NAME = r"""(words) => {
  for (const n of document.querySelectorAll('ul.decklist .deck .name')) {
    if (n.textContent.trim() !== words) continue;
    const g = document.createRange();
    g.selectNodeContents(n);
    const lines = new Set([...g.getClientRects()].map((r) => Math.round(r.top)));
    const text = n.closest('.info').querySelector('.text').getBoundingClientRect();
    const room = n.clientWidth - parseFloat(getComputedStyle(n).paddingRight);
    n.style.whiteSpace = 'nowrap';
    const whole = g.getBoundingClientRect().width;
    n.style.whiteSpace = '';
    return {column: text.width, lines: lines.size, fewest: Math.ceil(whole / room)};
  }
  return null;
}"""


@pytest.fixture
def screen(server):  # noqa: F811
    from PIL import Image
    from playwright.sync_api import sync_playwright

    sid, _ = _seed(server)
    server.app.state.gateway.decks.archidekt_budget.per_window = 100_000
    body = io.BytesIO()
    Image.new("RGB", (488, 680), (90, 120, 160)).save(body, "PNG")
    exe = _chromium_path()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])

        def make(key: str):
            ctx = browser.new_context(**SCREENS[key].context())
            ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
            ctx.route(
                re.compile(r"https://cards\.scryfall\.io/.*"),
                lambda r: r.fulfill(status=200, content_type="image/png", body=body.getvalue()),
            )
            return ctx.new_page()

        yield make
        browser.close()


def _open(page, base: str, path: str) -> None:
    url, _, state = path.partition("#")
    assert open_page(page, base + url).status == 200
    if state:
        page.evaluate(M.STATES[state][0])
        page.wait_for_selector(M.STATES[state][1], state="visible")
        settled(page)


@pytest.mark.parametrize("key", list(SCREENS))
def test_a_picture_and_its_empty_place_keep_their_size_at_large_text(screen, server, key):  # noqa: F811
    page = screen(key)
    bad = []
    for path in (
        "/collection?view=grid",
        "/collection?view=list",
        "/cards?q=sol",
        "/precons",
        "/decks",
        "/decks/42?view=grid",
        "/decks/42?view=stacks",
        "/decks/42?view=scroll",
        "/decks/42?view=grid#viewer",
        "/watchlist",
        "/users/alice",
    ):
        _open(page, server.base, path)
        page.evaluate(ps.LOADED, [PICTURE, 2])
        page.wait_for_function("() => [...document.images].every((i) => i.complete || i.loading === 'lazy')")
        redrawn(page)
        assert page.evaluate(ps.MARK), path
        page.evaluate(M.TEXT_SCALE, 2)
        redrawn(page)
        bad += [(path, x) for x in page.evaluate(ps.CHANGED, 1)]
        bad += [(path, x) for x in page.evaluate(ps.WORDS_OUT)]
    assert not bad, "\n".join(map(str, bad[:30]))


SIZE = """() => {
  const p = [...document.querySelectorAll('.ph')].find((e) => /^(Sol Ring|Forest|Island)$/.test(
    (e.querySelector('.nm') || e).textContent.trim()));
  const n = p.querySelector('.nm') || p;
  return parseFloat(getComputedStyle(n).fontSize) * p.getBoundingClientRect().width / p.offsetWidth;
}"""


@pytest.mark.parametrize("key", ["phone", "fold-600", "laptop"])
@pytest.mark.parametrize("path", ["/collection?view=grid", "/decks/42?view=grid", "/decks/42?view=scroll"])
def test_a_short_name_grows_with_the_text_inside_an_empty_picture_place(screen, server, path, key):  # noqa: F811
    page = screen(key)
    _open(page, server.base, path)
    redrawn(page)
    before = page.evaluate(SIZE)
    page.evaluate(M.TEXT_SCALE, 2)
    redrawn(page)
    page.wait_for_function("([js, least]) => (0, eval)(js)() >= least", arg=[SIZE, before * 1.8])


@pytest.mark.parametrize("path", ["/decks/42?view=stacks", "/decks/42?view=grid", "/collection?view=grid"])
@pytest.mark.parametrize("size", ["s", "l"])
def test_small_and_large_pictures_keep_their_size_too(screen, server, path, size):  # noqa: F811
    for key in ("phone", "fold-673", "laptop"):
        page = screen(key)
        _open(page, server.base, path)
        page.evaluate("(s) => document.documentElement.setAttribute('data-card-size', s)", size)
        redrawn(page)
        page.evaluate(ps.LOADED, [PICTURE, 2])
        redrawn(page)
        page.evaluate(ps.MARK)
        page.evaluate(M.TEXT_SCALE, 2)
        redrawn(page)
        assert page.evaluate(ps.CHANGED, 1) == [], key


@pytest.mark.parametrize("path", ["/collection?view=grid", "/decks/42?view=grid", "/decks/42?view=scroll"])
def test_a_long_name_stays_inside_a_picture_that_did_not_load(screen, server, path):  # noqa: F811
    page = screen("phone")
    for text in (1, 2):
        _open(page, server.base, path)
        page.evaluate(
            "(names) => document.querySelectorAll(':is(.cards,.cardgrid) .ph').forEach((p, i) => {"
            " (p.querySelector('.nm') || p).textContent = names[i % names.length]; })",
            LONG_NAMES,
        )
        if text > 1:
            page.evaluate(M.TEXT_SCALE, text)
        redrawn(page)
        ratios = page.evaluate(
            "() => [...document.querySelectorAll(':is(.cards,.cardgrid) .ph')].map((p) => { const r ="
            " p.parentElement.getBoundingClientRect(); return r.height / r.width; })"
        )
        assert ratios and max(ratios) < 1.42, (text, max(ratios))
        assert not page.evaluate(ps.WORDS_OUT), text


@pytest.mark.parametrize(("path", "words", "keys"), CAPSULES)
def test_a_capsule_keeps_its_side_padding_at_large_text(screen, server, path, words, keys):  # noqa: F811
    for key in keys:
        page = screen(key)
        _open(page, server.base, path)
        before = page.evaluate(SIDES, words)
        assert before, (key, words)
        if path.startswith("/admin"):
            bell_read(page)
        page.evaluate(M.TEXT_SCALE, 2)
        redrawn(page)
        after = page.evaluate(SIDES, words)
        assert len(after) == len(before), key
        for a, b in zip(after, before, strict=True):
            assert min(a) >= max(14, max(b)), (key, words, b, a)


@pytest.mark.parametrize(("path", "key", "least", "most"), TILES)
def test_a_deck_tile_gives_its_name_the_whole_column(screen, server, path, key, least, most):  # noqa: F811
    page = screen(key)
    _open(page, server.base, path)
    page.evaluate(M.TEXT_SCALE, 2)
    redrawn(page)
    got = page.evaluate(NAME, "Sample Commander Deck")
    assert got and got["column"] >= least and got["lines"] <= max(most, got["fewest"]), got
    assert got["fewest"] <= 2, got


@pytest.mark.parametrize(
    ("path", "fault"),
    [
        (
            "/collection?view=grid",
            ".cardgrid .cc:first-child .pic{margin-right:3px;width:calc(100% - 3px)!important}",
        ),
        ("/decks", "ul.decklist.grid .thumb{height:12.7rem!important}"),
        ("/decks/42?view=scroll", ".deckview .c > .ph .nm{position:relative;left:-40px}"),
    ],
)
def test_the_picture_check_sees_a_planted_fault(screen, server, path, fault):  # noqa: F811
    page = screen("phone")
    for planted in (False, True):
        _open(page, server.base, path)
        page.evaluate(ps.LOADED, [PICTURE, 2])
        redrawn(page)
        page.evaluate(ps.MARK)
        page.evaluate(M.TEXT_SCALE, 2)
        if planted:
            page.add_style_tag(content=fault)
        redrawn(page)
        found = page.evaluate(ps.CHANGED, 1) + page.evaluate(ps.WORDS_OUT)
        assert bool(found) is planted, found


PRINTINGS = """(big) => {
  const seen = document.querySelector(big ? '.ppbig' : '.pptile .ppimg').getBoundingClientRect();
  return [seen.width, seen.height];
}"""


@pytest.mark.parametrize("key", ["phone", "fold-720", "laptop"])
def test_the_pictures_of_the_printings_keep_their_size_at_every_width(screen, server, key):  # noqa: F811
    page = screen(key)
    _open(page, server.base, "/decks/42")
    page.evaluate("() => { MtgPrintPick.open({name: 'Sol Ring', onPick() {}}) }")
    page.wait_for_selector(".pptile .ppimg")
    widths = {"phone": (320, 360, 480, 640), "fold-720": (701, 720, 760, 884), "laptop": (900, 1000, 1280)}[
        key
    ]
    bad = []
    for big in (False, True):
        if big:
            page.locator(".pptile").first.click()
            page.wait_for_selector(".ppbig")
        for width in widths:
            resize(page, {"width": width, "height": 1000})
            got = []
            for px in (14, 28):
                page.evaluate(sized("(px) => { document.documentElement.style.fontSize = px + 'px' }"), px)
                redrawn(page)
                got.append(page.evaluate(PRINTINGS, big))
            if big and width >= 900:
                if min(got[0][0], got[1][0]) < 129 or abs(got[0][1] - got[0][0] * 1.4) > 2:
                    bad.append((width, big, got))
            elif any(abs(a - b) > 1 for a, b in zip(*got, strict=True)):
                bad.append((width, big, got))
    assert not bad, bad


PARTED = r"""() => [...document.querySelectorAll('.ph')].flatMap((p) => {
  const walk = document.createTreeWalker(p, NodeFilter.SHOW_TEXT), out = [];
  for (let t = walk.nextNode(); t; t = walk.nextNode())
    for (const m of t.data.matchAll(/[^\s-]+/g)) {
      const r = document.createRange();
      r.setStart(t, m.index); r.setEnd(t, m.index + m[0].length);
      if (new Set([...r.getClientRects()].map((b) => Math.round(b.top))).size > 1) out.push(m[0]);
    }
  return out;
})"""


@pytest.mark.parametrize("width", [320, 360])
@pytest.mark.parametrize(
    "path", ["/decks/42?view=stacks", "/decks/42?view=grid", "/decks/50?view=stacks", "/collection?view=grid"]
)
def test_no_word_parts_inside_an_empty_picture_place_at_large_text(screen, server, path, width):  # noqa: F811
    page = screen("phone")
    resize(page, {"width": width, "height": 780})
    _open(page, server.base, path)
    assert page.locator(".ph").count()
    parted = []
    for px in (28, 32):
        page.evaluate(sized("(px) => { document.documentElement.style.fontSize = px + 'px' }"), px)
        redrawn(page)
        redrawn(page)
        parted += page.evaluate(PARTED)
    assert parted == []


COVERED = r"""() => [...document.querySelectorAll('.deckview .c > .ph')].flatMap((p) => {
  const text = (e) => {
    const r = document.createRange(); r.selectNodeContents(e); return r.getBoundingClientRect();
  };
  const name = p.querySelector('.nm'), type = p.querySelector('.ty');
  if (!p.getClientRects().length || !type || !type.textContent.trim()) return [];
  return text(type).top < text(name).bottom - 1.5 ? [name.textContent] : [];
})"""


@pytest.mark.parametrize("size", ["s", "m"])
@pytest.mark.parametrize("width", [360, 390, 720])
def test_the_type_line_never_covers_the_name_in_stacks(screen, server, width, size):  # noqa: F811
    server.db.set_pref("user-1", "card.size", size)
    page = screen("phone")
    resize(page, {"width": width, "height": 780})
    _open(page, server.base, "/decks/42?view=stacks")
    for px in (14, 28):
        page.evaluate(sized("(px) => { document.documentElement.style.fontSize = px + 'px' }"), px)
        redrawn(page)
        redrawn(page)
        assert page.evaluate(COVERED) == [], px
    page.add_style_tag(content=".deckview .c > .ph > .ty{position:relative;top:-160px!important}")
    assert page.evaluate(COVERED)


MARKED = r"""() => [...document.querySelectorAll('.deckview .c:has(> .ph)')].flatMap((c) => {
  const box = (e) => {
    if (e.matches('.pip')) return e.getBoundingClientRect();
    const r = document.createRange(); r.selectNodeContents(e); return r.getBoundingClientRect();
  };
  return [...c.querySelectorAll(':scope > .owned, :scope > .finish')].flatMap((m) => {
    const a = m.getBoundingClientRect();
    return [...c.querySelectorAll('.nm, .ty, .pip')].filter((e) => {
      const b = box(e);
      return b.width && Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 &&
        Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1;
    }).map((e) => c.dataset.card + ' ' + e.className);
  });
})"""


NAME_SIZES = """() => Object.fromEntries([...document.querySelectorAll('.deckview .c > .ph')].map((p) =>
  [p.parentElement.dataset.card, parseFloat(getComputedStyle(p.querySelector('.nm')).fontSize) *
    p.getBoundingClientRect().width / p.offsetWidth]))"""


@pytest.mark.parametrize("view", ["stacks", "grid", "scroll"])
@pytest.mark.parametrize("width", [320, 360, 720])
def test_no_mark_lies_on_the_words_of_a_small_empty_place(screen, server, width, view):  # noqa: F811
    server.db.set_pref("user-1", "card.size", "s")
    page = screen("phone")
    resize(page, {"width": width, "height": 780})
    _open(page, server.base, f"/decks/42?view={view}")
    assert page.locator(".deckview .c > .owned").count()
    sizes = {}
    for px in (14, 28):
        page.evaluate(sized("(px) => { document.documentElement.style.fontSize = px + 'px' }"), px)
        redrawn(page)
        redrawn(page)
        assert page.evaluate(MARKED) == [], px
        sizes[px] = page.evaluate(NAME_SIZES)
    assert [k for k, v in sizes[28].items() if v < sizes[14][k] * 0.69] == []
    page.evaluate(sized("() => { document.documentElement.style.fontSize = '32px' }"))
    redrawn(page)
    redrawn(page)
    assert page.evaluate(MARKED) == [], 32
    page.add_style_tag(
        content=".deckview .c > .owned{inset:0!important;width:auto!important;height:auto!important}"
    )
    assert page.evaluate(MARKED)


COVER = """() => {
  const pic = document.querySelector('.coverart').getBoundingClientRect();
  const words = document.querySelector('.coverart').closest('.ds-cover').querySelector('.small');
  const r = document.createRange(); r.selectNodeContents(words);
  const q = r.getBoundingClientRect(), size = parseFloat(getComputedStyle(words).fontSize);
  return { pic: [Math.round(pic.width), Math.round(pic.height)], size,
    inside: q.top >= pic.top && q.bottom <= pic.bottom + 1, below: q.top >= pic.bottom - 1 };
}"""


@pytest.mark.parametrize("name", ["phone", "fold-600", "laptop"])
def test_a_missing_cover_keeps_its_size_and_its_words_double(screen, server, name):  # noqa: F811
    page = screen(name)
    _open(page, server.base, "/decks/42/settings")
    seen = []
    for px in (14, 28):
        page.evaluate(sized("(px) => { document.documentElement.style.fontSize = px + 'px' }"), px)
        redrawn(page)
        seen.append(page.evaluate(COVER))
    assert seen[0]["pic"] == seen[1]["pic"]
    assert seen[0]["inside"] and seen[1]["below"], seen
    assert seen[1]["size"] == pytest.approx(2 * seen[0]["size"], abs=0.1)


def test_a_hyphenated_name_stays_whole_in_narrow_text_columns(screen, server):  # noqa: F811
    page = screen("tablet")
    parted = []
    _open(page, server.base, "/decks/42?view=text")
    for width in range(750, 766, 3):
        resize(page, {"width": width, "height": 780})
        redrawn(page)
        redrawn(page)
        parted += page.evaluate(
            """(w) => [...document.querySelectorAll('.deckview ul.rows .name')].filter((n) => {
              const t = n.firstChild, m = /\\S+[-\\u2011]\\S+/.exec(t.data || '');
              if (!m) return false;
              const g = document.createRange(); g.setStart(t, m.index); g.setEnd(t, m.index + m[0].length);
              return new Set([...g.getClientRects()].map((q) => Math.round(q.top))).size > 1;
            }).map((n) => w + ' ' + n.textContent)""",
            width,
        )
    assert parted == []


DECK_TILES = """() => [...document.querySelectorAll('.home .recent a')].map((a) => {
  const pic = a.querySelector('.cover').getBoundingClientRect(), name = a.querySelector('span');
  const g = document.createRange();
  g.selectNodeContents(name);
  const words = g.getBoundingClientRect(), tile = a.getBoundingClientRect();
  return { width: pic.width, height: pic.height,
    whole: pic.left >= tile.left - 1 && pic.right <= tile.right + 1,
    below: words.top >= pic.bottom - 1,
    inside: words.bottom <= tile.bottom + 1,
    size: parseFloat(getComputedStyle(name).fontSize) };
})"""


@pytest.mark.parametrize("key", ["phone", "fold-600", "fold-720", "tablet", "laptop", "desktop", "app"])
def test_the_pictures_of_my_decks_keep_their_size_and_the_name_moves_below(screen, server, key):  # noqa: F811
    page = screen(key)
    _open(page, server.base, "/")
    page.wait_for_selector(".home .recent .rd a")
    plain = page.evaluate(DECK_TILES)
    assert plain and all(t["inside"] for t in plain)
    for px in (28, 32):
        page.evaluate(sized("(px) => { document.documentElement.style.fontSize = px + 'px' }"), px)
        redrawn(page)
        large = page.evaluate(DECK_TILES)
        for was, now in zip(plain, large, strict=True):
            grown = now["width"] / was["width"]
            assert now["height"] / was["height"] == pytest.approx(grown, abs=0.02), (key, px)
            if key in ("phone", "app"):
                assert 1.2 < grown <= px / 14 + 0.01, (key, px)
            else:
                assert now["width"] == pytest.approx(was["width"], abs=1), (key, px)
            assert now["whole"] and now["below"] and now["inside"], (key, px, now)
            assert now["size"] == pytest.approx(was["size"] * px / 14, abs=0.1)


@pytest.mark.parametrize("width", [600, 700, 800, 900, 1000, 1100, 1200, 1279, 1440, 1920])
def test_the_pictures_of_my_decks_keep_their_size_in_every_computer_window(screen, server, width):  # noqa: F811
    page = screen("laptop")
    resize(page, {"width": width, "height": 900})
    _open(page, server.base, "/")
    page.wait_for_selector(".home .recent .rd a")
    plain = [t["width"] for t in page.evaluate(DECK_TILES)]
    for px in (28, 32):
        page.evaluate(sized("(px) => { document.documentElement.style.fontSize = px + 'px' }"), px)
        redrawn(page)
        assert [t["width"] for t in page.evaluate(DECK_TILES)] == pytest.approx(plain, abs=1), px


NOT_LOADED = """() => {
  for (const p of document.querySelectorAll('.deckview .c > .ph')) {
    const i = document.createElement('img');
    i.alt = p.parentElement.dataset.card;
    i.src = 'https://cards.scryfall.io/gone.jpg';
    p.replaceWith(i);
  }
}"""
ON_THE_COUNT = r"""() => [...document.querySelectorAll('.deckview .c:has(> .ph)')].flatMap((c) => {
  const p = c.querySelector(':scope > .ph'), a = c.querySelector(':scope > .qty').getBoundingClientRect();
  const out = [], walk = document.createTreeWalker(p, NodeFilter.SHOW_TEXT);
  for (let t = walk.nextNode(); t; t = walk.nextNode()) {
    const r = document.createRange();
    r.selectNodeContents(t);
    if ([...r.getClientRects()].some((b) => (b.left - a.left) / a.width + (b.top - a.top) / a.height < 0.95))
      out.push(c.dataset.card + ' on the count');
    for (const m of t.data.matchAll(/\S+/g)) {
      r.setStart(t, m.index); r.setEnd(t, m.index + m[0].length);
      if (new Set([...r.getClientRects()].map((b) => Math.round(b.top))).size > 1) out.push(m[0] + ' in two');
    }
  }
  return out;
})"""


@pytest.mark.parametrize("view", ["stacks", "grid", "scroll"])
@pytest.mark.parametrize(
    "width,size", [(w, "m") for w in (320, 360, 390, 600, 834, 1280)] + [(320, "s"), (360, "s")]
)
def test_a_deck_picture_that_did_not_load_keeps_its_name_in_view(screen, server, width, view, size):  # noqa: F811
    server.db.set_pref("user-1", "card.size", size)
    page = screen("phone")
    page.context.unroute_all()
    page.context.route(re.compile(r"https://cards\.scryfall\.io/.*"), lambda r: r.fulfill(status=404))
    resize(page, {"width": width, "height": 800})
    _open(page, server.base, f"/decks/42?view={view}")
    count = page.locator(".deckview .c > .ph").count()
    page.evaluate(NOT_LOADED)
    page.wait_for_function(
        "(n) => document.querySelectorAll('.deckview .c > .img-fallback').length === n", arg=count
    )
    bad = {}
    for px in (14, 28, 32):
        page.evaluate(sized("(px) => { document.documentElement.style.fontSize = px + 'px' }"), px)
        redrawn(page)
        redrawn(page)
        bad[px] = page.evaluate(ON_THE_COUNT) + page.evaluate(MARKED)
    assert not any(bad.values()), {px: (len(v), v[:6]) for px, v in bad.items()}


FIRST_CARD = """() => {
  const r = document.querySelector('.gf-row .gf-card').getBoundingClientRect();
  return [r.width, r.height];
}"""


@pytest.mark.parametrize("size", ["s", "m", "l"])
@pytest.mark.parametrize("loaded", [False, True])
def test_goldfish_cards_keep_their_size_where_the_side_bar_begins(screen, server, loaded, size):  # noqa: F811
    server.db.set_pref("user-1", "card.size", size)
    page = screen("phone")
    bad = []
    for width in (360, 599, 600, 601, 673):
        resize(page, {"width": width, "height": 800})
        _open(page, server.base, "/decks/42/goldfish")
        if loaded:
            page.evaluate(ps.LOADED, [PICTURE, 1])
        got = []
        for px in (14, 28, 32):
            page.evaluate(sized("(px) => { document.documentElement.style.fontSize = px + 'px' }"), px)
            redrawn(page)
            got.append(page.evaluate(FIRST_CARD))
        if any(abs(a - b) > 1 for later in got[1:] for a, b in zip(got[0], later, strict=True)):
            bad.append((width, got))
    assert not bad, bad
