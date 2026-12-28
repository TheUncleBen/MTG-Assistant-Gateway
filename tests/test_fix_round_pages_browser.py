# ruff: noqa: E501
from __future__ import annotations

import re

import pytest

from . import ui_matrix as M
from .test_loop_pass1_browser import _sweep
from .test_overflow_sweep_browser import LONG_CATS, PRECON_WORDS, _seed, server  # noqa: F401
from .test_scan_browser import _chromium_path
from .test_suggest_browser import Server
from .waits import open_page, redrawn, reload_page, settled, sized

pytest.importorskip("playwright")

SCREENS = [d.key for d in M.DISPLAYS]
BY_KEY = {d.key: d for d in M.DISPLAYS}


def _wrong(res) -> list:
    assert res.errors == []
    assert res.probes
    return [p for p in res.probes if p[4]]


TRAIL = """() => {
  const mid = e => { const r = e.getBoundingClientRect(); return r.top + r.height / 2; };
  const rows = [...document.querySelectorAll('.mm-item')].filter(r => r.getClientRects().length);
  if (!rows.length) return 'no rows';
  return rows.map(r => [r.dataset.card, mid(r.querySelector('.mm-sum > .chev')) - mid(r.querySelector(':scope > .kebab'))])
    .filter(x => Math.abs(x[1]) > 1).map(x => x[0] + ' ' + x[1].toFixed(1)).join(' | ');
}"""


@pytest.mark.parametrize("display", SCREENS)
def test_a_card_models_chevron_and_menu_sit_on_one_line(server: Server, display: str) -> None:  # noqa: F811
    pages = ["/history/models", "/history/models#mmopen"]
    assert _wrong(_sweep(server, pages, [display], (1, 2), kinds=set(), probe=TRAIL)) == []


HEADERS = """() => {
  const clear = c => c === 'transparent' || /, 0\\)$/.test(c);
  const drawn = e => { const c = e && getComputedStyle(e);
    return e && e.getClientRects().length > 0 && c.visibility === 'visible' && parseFloat(c.opacity) > .5 && !clear(c.color); };
  const box = e => { const r = document.createRange(); r.selectNodeContents(e); return r.getBoundingClientRect(); };
  const bad = new Set();
  const lists = [...document.querySelectorAll('.deckview.table ul.rows')].filter(drawn);
  if (!lists.length) return 'no table';
  for (const ul of lists) {
    const th = ul.querySelector(':scope > .th');
    for (const [css, word] of [['.q', 'Qty'], [':nth-child(2)', 'Name'], ['.mv', 'MV'], ['.mc', 'Cost'],
      ...((innerWidth < 800 || ul.clientWidth < 16 * parseFloat(getComputedStyle(ul).fontSize)) ? [] : [['.ty', 'Type'], ['.set', 'Set'], ['.price', 'Price']])]) {
      const h = th.querySelector(css);
      if (!drawn(h) || h.textContent !== word) { bad.add(word + ' has no label'); continue; }
      const hb = box(h), tb = th.getBoundingClientRect();
      if (hb.top < tb.top - 1 || hb.bottom > tb.bottom + 1 || hb.right > innerWidth) bad.add(word + ' label cut');
      for (const row of ul.querySelectorAll(':scope > .row')) {
        const v = row.querySelector(css === ':nth-child(2)' ? '.n' : css);
        if (!v.textContent.trim() && !v.children.length) continue;
        if (!drawn(v)) { bad.add(word + ' value is not drawn'); continue; }
        const a = h.getBoundingClientRect(), b = v.getBoundingClientRect();
        if (Math.abs(a.left - b.left) > 1 && Math.abs(a.right - b.right) > 1) bad.add(word + ' value is not under its label');
      }
    }
    for (const line of ul.querySelectorAll(':scope > .th, :scope > .row')) {
      const parts = [...line.children].filter(e => drawn(e) && e.textContent.trim() && getComputedStyle(e).position !== 'absolute').map(e => [e, box(e)]);
      parts.forEach(([p, a], i) => parts.slice(i + 1).forEach(([q, b]) => {
        if (a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 2 && b.top < a.bottom - 2) bad.add(p.className + ' overlaps ' + q.className);
      }));
    }
  }
  return [...bad].join(' | ');
}"""


@pytest.mark.parametrize("display", SCREENS)
def test_every_value_of_the_table_view_has_its_label(server: Server, display: str) -> None:  # noqa: F811
    pages = ["/decks/42?view=table", "/decks/50?view=table"]
    assert _wrong(_sweep(server, pages, [display], (1, 2), kinds=set(), probe=HEADERS)) == []


@pytest.mark.parametrize("width", (300, 320, 340))
def test_the_table_keeps_its_labels_on_the_narrowest_screens(server: Server, width: int) -> None:  # noqa: F811
    _skip_without_chromium()
    with _browser(server) as open_at:
        page = open_at("/decks/42?view=table", "phone", 2, width=width)
        assert page.evaluate(HEADERS) == ""


BROWSER_TEXT = sized("() => document.documentElement.style.setProperty('font-size', '200%', 'important')")


@pytest.mark.parametrize("display", SCREENS)
def test_the_table_keeps_its_columns_when_the_browser_enlarges_text(server: Server, display: str) -> None:  # noqa: F811
    _skip_without_chromium()
    with _browser(server) as open_at:
        for path in ("/decks/42?view=table", "/decks/50?view=table"):
            page = open_at(path, display)
            page.evaluate(BROWSER_TEXT)
            redrawn(page)
            assert page.evaluate(HEADERS) == ""
            assert page.evaluate(WIDTH) == ""
            page.context.close()


SHOWN = "() => [...document.querySelectorAll('.deckview.table ul.rows > .th > .ty')].filter(e => e.getClientRects().length).length"
MARKED = """() => { const bad = [];
  for (const row of document.querySelectorAll('.deckview.table ul.rows > .row')) {
    const m = document.createElement('span'); m.className = 'compmark'; m.textContent = 'Companion'; row.append(m);
    const g = m.getBoundingClientRect().top - row.querySelector('.ty').getBoundingClientRect().bottom;
    if (g < 2) bad.push(g);
  }
  return bad; }"""


@pytest.mark.parametrize("width", (776, 790, 800))
@pytest.mark.parametrize("text", ("200%", "browser"))
def test_columns_shown_at_normal_size_stay_when_text_is_enlarged(
    server: Server,  # noqa: F811
    width: int,
    text: str,
) -> None:
    _skip_without_chromium()
    with _browser(server) as open_at:
        page = open_at("/decks/42?view=table", "fold-800", width=width)
        before = page.evaluate(SHOWN)
        assert before
        page.evaluate(BROWSER_TEXT) if text == "browser" else page.evaluate(M.TEXT_SCALE, 2)
        redrawn(page)
        assert page.evaluate(SHOWN) == before
        assert page.evaluate(HEADERS.replace("innerWidth < 800 ||", "")) == ""
        assert page.evaluate(MARKED) == []


NAMES = """([rows, name, button, box]) => {
  const bad = [], all = [...document.querySelectorAll(rows)].filter(r => r.querySelector(name) && r.getClientRects().length);
  if (!all.length) return ['no rows'];
  for (const r of all) {
    const rg = document.createRange(), n = r.querySelector(name); rg.selectNodeContents(n);
    const k = r.querySelector(button).getBoundingClientRect(), b = (box ? r.querySelector(box) : r).getBoundingClientRect();
    const said = n.textContent.slice(0, 30);
    if (k.right > r.getBoundingClientRect().right + 1) bad.push(said + ': the menu button leaves its row');
    for (const t of rg.getClientRects()) {
      if (t.top < b.top || t.bottom > b.bottom + 1 || t.left < b.left || t.right > b.right + 1) bad.push(said + ': cut');
      if (t.left < k.right - 1 && k.left < t.right - 1 && t.top < k.bottom - 1 && k.top < t.bottom - 1) bad.push(said + ': under the menu button');
    }
  }
  return [...new Set(bad)];
}"""


@pytest.mark.parametrize("display", SCREENS)
@pytest.mark.parametrize(
    ("path", "parts"),
    (
        ("/", [".home .recent .rd", "a span", ".kebab", "a"]),
        ("/decks/42/compare?with=50", [".cmp-t .tr", ".nm", ".kebab", ""]),
    ),
)
def test_names_are_whole_beside_their_menu_button(
    server: Server,  # noqa: F811
    path: str,
    parts: list[str],
    display: str,
) -> None:
    _skip_without_chromium()
    wrong = []
    with _browser(server) as open_at:
        for text in ("100%", "200%", "browser"):
            page = open_at(path, display, 2 if text == "200%" else 1)
            if text == "browser":
                page.evaluate(BROWSER_TEXT)
                redrawn(page)
            wrong += [(text, said) for said in page.evaluate(NAMES, parts)]
            page.context.close()
    assert wrong == []


TILES = """() => [...document.querySelectorAll('.home .recent a')].map(a => { const r = a.getBoundingClientRect(), s = a.querySelector('span').getBoundingClientRect();
  return [Math.round(r.width), Math.round(r.height), s.top >= r.top - 1 && s.bottom <= r.bottom + 1 && s.right <= r.right + 1]; })"""


@pytest.mark.parametrize("display", SCREENS)
def test_the_deck_tiles_of_home_keep_their_size_without_scripts(server: Server, display: str) -> None:  # noqa: F811
    _skip_without_chromium()
    server.ark.decks[42]["name"] = "Asmoranomardicadaistinaculdacar and friends"
    with _browser(server) as open_at:
        with_scripts = open_at("/", display).evaluate(TILES)
        page = open_at("/", display, scripts=False)
        without = page.evaluate(TILES)
        if without:
            assert [t[0] for t in without] == [t[0] for t in with_scripts]
            assert all(whole and high <= wide for wide, high, whole in without), without
        else:
            assert page.locator("noscript a[href='/']").count()


def test_one_long_word_stays_beside_the_menu_button_on_compare(server: Server) -> None:  # noqa: F811
    _skip_without_chromium()
    with _browser(server) as open_at:
        for display, text in (("phone", 1), ("phone", 2), ("app", 2), ("laptop", 2)):
            page = open_at("/decks/42/compare?with=50", display, text)
            page.evaluate(
                "() => { for (const n of document.querySelectorAll('.cmp-t .nm')) n.textContent = 'Asmoranomardicadaistinaculdacar'; }"
            )
            redrawn(page)
            assert page.evaluate(NAMES, [".cmp-t .tr", ".nm", ".kebab", ""]) == []
            assert page.evaluate(WIDTH) == ""


PANELS = """() => {
  const clear = c => c === 'transparent' || /, 0\\)$/.test(c) || /\\/ 0\\)$/.test(c);
  const box = e => { const c = getComputedStyle(e);
    if (!e.getClientRects().length || c.visibility !== 'visible' || clear(c.backgroundColor)) return false;
    const edges = ['Top', 'Right', 'Bottom', 'Left'].filter(s => parseFloat(c['border' + s + 'Width']) > 0
      && c['border' + s + 'Style'] !== 'none' && !clear(c['border' + s + 'Color']));
    return edges.length > 2 || (c.outlineStyle !== 'none' && parseFloat(c.outlineWidth) > 0) || c.boxShadow !== 'none'; };
  const control = 'button, a, input, select, textarea, summary, label, [role=button], [role=tablist], [role=group]';
  const panels = [...document.querySelectorAll('.panel, .card, .ui-card')].filter(box);
  const bad = new Set();
  for (const p of panels) for (const e of p.querySelectorAll('div, section, article, aside, ul, ol, details, fieldset, table')) {
    if (e.matches(control) || e.closest(control) || !e.children.length || !box(e)) continue;
    bad.add(e.tagName.toLowerCase() + '.' + e.className + ' in ' + (p.id || p.className));
  }
  return [...bad].join(' | ');
}"""


@pytest.mark.parametrize("part", (0, 1, 2))
@pytest.mark.parametrize("display", ("app", "laptop"))
def test_no_page_has_a_panel_inside_a_panels_edge(server: Server, display: str, part: int) -> None:  # noqa: F811
    pages = [p for p in M.pages("PENDING") if "#" not in p] + ["/decks/44"]
    texts = (1, 2) if part == 0 else (1,)
    assert _wrong(_sweep(server, pages[part::3], [display], texts, kinds=set(), probe=PANELS)) == []


FOLD = """() => {
  const f = document.querySelector('.description .ui-fold'), b = document.querySelector('.description .ui-fold-more');
  if (!f || !b) return 'no description';
  const bad = [];
  if (!f.classList.contains('folded') || b.hidden) bad.push('not folded');
  if (!b.getClientRects().length) bad.push('no Show more to press');
  const shut = f.getBoundingClientRect().height;
  b.click();
  if (b.textContent !== 'Show less' || f.scrollHeight > f.clientHeight + 1 || f.getBoundingClientRect().height <= shut) bad.push('Show more left it cut');
  const last = f.querySelector('p:last-child');
  if (!last || !last.textContent.replace(/\\s+/g, ' ').endsWith('That is the end of the description.')) bad.push('not the whole text');
  if ([...f.children].some(p => !p.getClientRects().length)) bad.push('a paragraph is not drawn');
  if (last && last.getBoundingClientRect().bottom > f.getBoundingClientRect().bottom + 1) bad.push('the last line is cut');
  return bad.join(' | ');
}"""


@pytest.mark.parametrize("display", SCREENS)
def test_a_folded_description_cuts_no_line_and_leaves_its_button_in_the_middle(
    server: Server,  # noqa: F811
    display: str,
) -> None:
    res = _sweep(server, ["/decks/42"], [display], (1, 2), kinds={"clipped", "stranded"})
    assert res.errors == []
    assert [f.line() for f in res.findings] == []


WIDTH = """() => { const over = document.documentElement.scrollWidth - document.documentElement.clientWidth;
  return over > 0 ? over + ' px too wide' : ''; }"""


def test_a_long_link_in_a_description_does_not_widen_the_page(server: Server) -> None:  # noqa: F811
    server.ark.decks[42]["description"] = "The list: https://example.test/" + "longwords" * 14
    res = _sweep(server, ["/decks/42"], ["phone", "laptop"], (1, 2), kinds=set(), probe=WIDTH)
    assert _wrong(res) == []


@pytest.mark.parametrize("display", SCREENS)
def test_a_precon_shows_its_whole_description_under_show_more(server: Server, display: str) -> None:  # noqa: F811
    assert (
        _wrong(_sweep(server, ["/decks/42", "/decks/44"], [display], (1, 2), kinds=set(), probe=FOLD)) == []
    )


def test_a_description_of_twelve_thousand_characters_is_shown_whole(server: Server) -> None:  # noqa: F811
    end = "That is the end of the description."
    long = (PRECON_WORDS.removesuffix(end) + "\n\n") * 20
    server.ark.decks[42]["description"] = long[: 12_000 - len(end)] + end
    assert len(server.ark.decks[42]["description"]) == 12_000
    res = _sweep(server, ["/decks/42"], ["phone", "laptop"], (1, 2), kinds=set(), probe=FOLD)
    assert _wrong(res) == []


def _skip_without_chromium() -> None:
    if _chromium_path() == "missing":
        pytest.skip("no Chromium available for Playwright")


class _browser:
    def __init__(self, server: Server) -> None:  # noqa: F811
        self.server = server

    def __enter__(self):
        from playwright.sync_api import sync_playwright

        self.sid, _ = _seed(self.server)
        self.server.app.state.gateway.decks.archidekt_budget.per_window = 100_000
        exe = _chromium_path()
        self.play = sync_playwright().start()
        self.browser = self.play.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        return self.open

    def open(self, path: str, display: str, text: int = 1, *, width: int = 0, scripts: bool = True):
        kw = BY_KEY[display].context()
        if width:
            kw["viewport"] = {**kw["viewport"], "width": width}
        ctx = self.browser.new_context(**kw, java_script_enabled=scripts)
        ctx.add_cookies([{"name": "mtg_session", "value": self.sid, "url": self.server.base}])
        ctx.route(re.compile(r"https://cards\.scryfall\.io/.*"), lambda route: route.abort())
        page = ctx.new_page()
        if not scripts:
            page.goto(self.server.base + path, wait_until="domcontentloaded")
            page.wait_for_load_state("load")
            return page
        open_page(page, self.server.base + path)
        if text > 1:
            page.evaluate(M.TEXT_SCALE, text)
        redrawn(page)
        return page

    def __exit__(self, *exc) -> None:
        self.browser.close()
        self.play.stop()


CHIP = """(want) => {
  const chip = document.querySelector('.quickrow .addto'), cross = getComputedStyle(chip.querySelector('svg')), words = chip.querySelector('.t'), row = chip.closest('.quickrow');
  const bad = [];
  if (words.textContent !== want) bad.push('not the whole name');
  if (document.documentElement.scrollWidth > document.documentElement.clientWidth)
    bad.push('the page is ' + document.documentElement.scrollWidth + ' px wide');
  const rg = document.createRange(); rg.selectNodeContents(words);
  const c = chip.getBoundingClientRect(), x = chip.querySelector('svg').getBoundingClientRect(), r = row.getBoundingClientRect();
  for (const t of rg.getClientRects()) {
    if (t.left < c.left || t.right > c.right || t.top < c.top || t.bottom > c.bottom) bad.push('a line leaves the chip');
    if (t.right > x.left) bad.push('a line runs under the x');
  }
  if (x.width < 10 || x.left < c.left || x.right > c.right || x.top < c.top || x.bottom > c.bottom) bad.push('the x is not in the chip');
  if (c.left < r.left - 1 || c.right > r.right + 1) bad.push('the chip leaves its row');
  if (cross.visibility !== 'visible' || parseFloat(cross.opacity) < .5) bad.push('the x is hidden');
  if (c.height < 44) bad.push('the chip is ' + c.height + ' px tall');
  return [...new Set(bad)].join(' | ');
}"""


@pytest.mark.parametrize("display", SCREENS)
def test_add_a_card_here_never_widens_the_page(server: Server, display: str) -> None:  # noqa: F811
    _skip_without_chromium()
    wrong = []
    with _browser(server) as open_at:
        for text in (1, 2):
            for name in LONG_CATS:
                page = open_at("/decks/50", display, text)
                was = page.evaluate("() => [innerWidth, document.documentElement.scrollWidth]")
                page.locator(".stackhead", has_text=name).locator(".kebab").click()
                page.locator("[role=menuitem]:visible", has_text="Add a card here").click()
                page.locator(".quickrow .addto").wait_for(timeout=5000)
                settled(page)
                if text > 1:
                    page.evaluate(
                        sized(
                            "() => { const c = document.querySelector('.addto');"
                            " for (const e of [c, ...c.querySelectorAll('*')]) if (!e.style.fontSize)"
                            " e.style.setProperty('font-size', getComputedStyle(e).fontSize); }"
                        )
                    )
                redrawn(page)
                now = page.evaluate("() => [innerWidth, document.documentElement.scrollWidth]")
                said = page.evaluate(CHIP, name)
                if said or now != was:
                    wrong.append((text, name[:12], was, now, said))
                page.context.close()
    assert wrong == []


PRESS = """([sel, way, key]) => {
  const bar = document.querySelector(sel), on = () => bar.querySelector('[role=tab][aria-selected=true]');
  bar.setAttribute('aria-orientation', way);
  on().focus();
  on().dispatchEvent(new KeyboardEvent('keydown', {key, bubbles: true, cancelable: true}));
  return on().innerText.trim();
}"""


@pytest.mark.parametrize(
    ("path", "bar"),
    (("/decks/new", ".nd-tabs"), ("/collection?add=card", ".coltabs")),
)
def test_the_arrow_keys_follow_a_tab_list_that_stands_in_a_column(
    server: Server,  # noqa: F811
    path: str,
    bar: str,
) -> None:
    _skip_without_chromium()
    with _browser(server) as open_at:
        page = open_at(path, "phone", 2)
        tabs = page.locator(f"{bar} [role=tab]")
        words = [tabs.nth(i).inner_text().strip() for i in range(tabs.count())]
        tabs.first.click()
        for way, key, want in (
            ("vertical", "ArrowDown", 1),
            ("vertical", "ArrowUp", 0),
            ("vertical", "ArrowRight", 1),
            ("vertical", "ArrowLeft", 0),
            ("horizontal", "ArrowRight", 1),
            ("horizontal", "ArrowUp", 1),
            ("horizontal", "ArrowDown", 1),
        ):
            assert page.evaluate(PRESS, [bar, way, key]) == words[want], (way, key)


def test_the_export_menus_tabs_follow_the_arrow_keys(server: Server) -> None:  # noqa: F811
    _skip_without_chromium()
    with _browser(server) as open_at:
        page = open_at("/decks", "laptop")
        page.locator(".deck .kebab").first.click()
        page.locator("[role=menuitem]:visible", has_text="Export").first.click()
        bar = page.locator(".mtgbox [role=tablist]:visible")
        bar.wait_for(timeout=5000)
        bar.evaluate("(b) => b.setAttribute('aria-orientation', 'vertical')")
        assert bar.get_attribute("aria-orientation") == "vertical"
        chosen = bar.locator("[aria-selected=true]")
        first = chosen.inner_text()
        chosen.focus()
        page.keyboard.press("ArrowDown")
        assert chosen.inner_text() != first
        page.keyboard.press("ArrowUp")
        assert chosen.inner_text() == first


def test_comments_without_scripts_do_not_say_they_are_loading(server: Server) -> None:  # noqa: F811
    _skip_without_chromium()
    with _browser(server) as open_at:
        said = open_at("/decks/42", "laptop", scripts=False).locator("#comments .thread").inner_text()
        assert said.strip() == "Comments from Archidekt appear here."


def test_the_comments_heading_names_the_comments_once(server: Server) -> None:  # noqa: F811
    _skip_without_chromium()
    with _browser(server) as open_at:
        page = open_at("/decks/42", "laptop")
        assert "appear here" not in page.locator("#comments .thread").inner_text()
        name = page.locator("#comments h2")
        page.locator("#comments").scroll_into_view_if_needed()
        page.locator("#comments .thread .ui-empty").wait_for()
        assert name.inner_text().strip() == "Comments"
        said = {"id": 1, "text": "Nice", "owner": {"id": 9, "username": "amy"}, "points": 0, "replies": []}
        got = {"ok": True, "me": 1, "count": 1, "comments": [said], "has_more": False}
        page.route("**/social/api/decks/42/comments*", lambda r: r.fulfill(json=got))
        reload_page(page)
        page.locator("#comments").scroll_into_view_if_needed()
        page.wait_for_function("() => document.querySelector('#comments [data-count]').textContent !== ''")
        assert re.fullmatch(r"Comments\s+\d+", name.inner_text()), name.inner_text()
        page.get_by_role("heading", name=re.compile(r"^Comments \d+$")).wait_for(timeout=2000)
