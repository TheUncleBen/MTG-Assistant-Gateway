from __future__ import annotations

import re
from pathlib import Path

import pytest

import mtg_gateway

from . import ui_matrix as M
from .test_overflow_sweep_browser import _seed, server  # noqa: F401
from .test_scan_browser import _chromium_path
from .waits import open_page, poll, redrawn, reload_page, resize

pytest.importorskip("playwright")

STATIC = Path(mtg_gateway.__file__).parent / "static"

MEASURED = """() => {
  const path = (e) => { const a = []; while (e && e !== document.body) { let n = 1, s = e;
    while ((s = s.previousElementSibling)) n++; a.push(e.tagName + n); e = e.parentElement; }
    return a.reverse().join('>'); };
  const out = {};
  const all = document.querySelectorAll('.rbar, .btn-row, .has-btn-row, .hubseg, .ui-seg, .sizeseg, .segc');
  for (const e of all) {
    if (!e.getClientRects().length) continue;
    const r = e.getBoundingClientRect();
    out[path(e)] = [[...e.classList].filter((c) => !/^more-/.test(c)).sort().join(' '), Math.round(r.height)];
  }
  return out; }"""

LABELS = """() => [...document.querySelectorAll('.bn-row')].map((r) => {
  const m = r.querySelector('.meta'), n = r.querySelector('.nm');
  if (!m || !m.firstElementChild || !m.getClientRects().length) return null;
  const a = m.firstElementChild.getBoundingClientRect(), b = n.getBoundingClientRect();
  return {under: a.top >= b.bottom - 2, off: Math.round(a.left - b.left)}; }).filter(Boolean)"""

SEALED = """() => {
  const shown = (e) => e.getClientRects().length > 0 && getComputedStyle(e).visibility !== 'hidden';
  const out = [];
  for (const box of document.querySelectorAll('.mtgbox')) {
    if (!shown(box)) continue;
    const each = (q, f) => box.querySelectorAll(q).forEach(f);
    each('[role=tabpanel][hidden], [data-pane][hidden], .lp-face[hidden]',
      (p) => { if (!shown(p)) out.push('pane ' + (p.id || p.dataset.pane)); });
    each('button[role=tab]', (t) => { if (shown(t)) out.push('tab ' + t.textContent.trim()); });
    each('button[data-copy]', (t) => { if (shown(t)) out.push('copy ' + t.dataset.copy); });
  }
  return out; }"""

OVERLAP = """(sel) => { const r = [...document.querySelectorAll(sel)].filter((e) => e.getClientRects().length)
  .map((e) => e.getBoundingClientRect());
  return r.slice(1).filter((x, i) => x.top < r[i].bottom - 1).length; }"""


@pytest.fixture
def pages(server):  # noqa: F811
    from playwright.sync_api import sync_playwright

    sid, _ = _seed(server)
    server.app.state.gateway.decks.archidekt_budget.per_window = 100_000
    exe = _chromium_path()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])

        def opened(path: str, width: int, *, scripts: bool = True, scale: float = 1):
            ctx = browser.new_context(viewport={"width": width, "height": 1000}, java_script_enabled=scripts)
            ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
            page = ctx.new_page()
            if not scripts:
                assert page.goto(server.base + path, wait_until="domcontentloaded").status == 200
                page.wait_for_load_state("load")
                return page
            open_page(page, server.base + path, timeout=30_000)
            if scale != 1:
                page.evaluate(M.TEXT_SCALE, scale)
                redrawn(page)
            return page

        yield opened
        browser.close()


def _same_as_fresh(pages, path: str, narrow: int) -> dict:
    fresh = pages(path, 1920, scale=2)
    want = fresh.evaluate(MEASURED)
    fresh.context.close()
    page = pages(path, narrow, scale=2)
    resize(page, {"width": 1920, "height": 1000})
    redrawn(page)
    try:
        poll(page, lambda: page.evaluate(MEASURED) == want, timeout=3_000)
    except Exception:
        pass
    got = page.evaluate(MEASURED)
    page.context.close()
    return {k: (got.get(k), want.get(k)) for k in {*got, *want} if got.get(k) != want.get(k)}


@pytest.mark.parametrize(
    "path", ["/decks", "/search", "/collection?view=grid", "/binder", "/decks/42", "/history", "/watchlist"]
)
def test_a_widened_window_looks_like_a_fresh_page(pages, path: str) -> None:
    for narrow in (620, 720):
        assert _same_as_fresh(pages, path, narrow) == {}, (path, narrow)


def _left_on(source: str, family: str) -> set[str]:
    taken = {
        n
        for names in re.findall(r"classList\.remove\(([^)]*)\)", source)
        for n in re.findall(r'"([\w-]+)"', names)
    }
    taken |= set(re.findall(r'classList\.toggle\("([\w-]+)"', source))
    return {n for n in re.findall(r'"([\w-]+)"', source) if n.startswith(family)} - taken


@pytest.mark.parametrize("family", ["rb-", "seg-"])
def test_every_layout_that_is_put_on_is_taken_off_again(family: str) -> None:
    for path in sorted(STATIC.glob("*.js")):
        assert _left_on(path.read_text("utf-8"), family) == set(), path.name


def test_the_layout_check_finds_a_planted_one() -> None:
    planted = (
        'b.classList.remove("rb-one", "rb-two");\nb.classList.add("rb-one");\nb.classList.add("rb-nine");'
    )
    assert _left_on(planted, "rb-") == {"rb-nine"}


@pytest.mark.parametrize("scale", [1, 2])
def test_binder_labels_start_where_the_name_starts(pages, scale: int) -> None:
    widths = (360, 940, 980, 1040, 1100, 1280, 1920) if scale == 1 else (1280, 1920, 2200, 2400)
    for select in (False, True):
        for width in widths:
            page = pages("/binder?show=all", width, scale=scale)
            if select:
                page.locator(".bn-select:visible").first.click()
                redrawn(page)
            rows = page.evaluate(LABELS)
            assert rows, (width, scale, select)
            assert all(r["off"] == 0 for r in rows if r["under"]), (width, scale, select, rows)
            page.context.close()


BOXES = {
    "/decks/42/export": "#export .xpane",
    "/collection?add=1": "#col-addform",
    "/collection?add=import": "#col-importform",
    "/lists/custom?new=1": "#cc-box .lp-face",
    "/decks/new": "#newdeck .nd-src",
}


@pytest.mark.parametrize("path", list(BOXES))
def test_without_scripts_a_box_shows_all_it_holds(pages, path: str) -> None:
    for width in (360, 1280):
        page = pages(path, width, scripts=False)
        sealed = page.evaluate(SEALED)
        assert sealed == [], (path, width, sealed)
        assert page.locator(BOXES[path]).first.is_visible(), path
        if path != "/decks/new":
            panes = page.locator(".mtgbox [data-pane]:visible")
            heads = page.locator(".mtgbox [data-pane]:visible > noscript h3:visible")
            assert heads.count() == panes.count() >= 2, path
        assert page.evaluate(OVERLAP, BOXES[path]) == 0, (path, width)
        page.context.close()


def test_without_scripts_the_export_box_gives_every_list_and_file(pages) -> None:
    page = pages("/decks/42/export", 1280, scripts=False)
    assert page.locator("#export textarea:visible").count() == page.locator("#export textarea").count() >= 2
    links = page.locator("#export .files a")
    assert links.count() >= 8 and all(links.nth(i).is_visible() for i in range(links.count()))
    page.context.close()


def test_with_scripts_the_export_box_shows_one_pane_and_its_own_copy(pages) -> None:
    page = pages("/decks/42/export", 1280)
    tabs = page.locator("#export [role=tab]")
    assert tabs.first.is_visible()
    for i in range(tabs.count()):
        tabs.nth(i).click()
        key = tabs.nth(i).get_attribute("data-tab")
        assert page.locator("#export .xpane:visible").count() == 1
        assert page.locator(f"#export .xpane[data-pane={key}]").is_visible()
        copies = page.locator("#export button[data-copy]:visible")
        assert copies.count() == (0 if key == "exp-files" else 1)
    page.context.close()


def test_the_no_scripts_check_finds_a_planted_pane(pages) -> None:
    page = pages("/decks/42/export", 1280)
    page.evaluate(
        "() => { const p = document.createElement('div'); p.id = 'planted'; p.hidden = true;"
        " p.setAttribute('role', 'tabpanel'); document.querySelector('#export .body').append(p); }"
    )
    assert "pane planted" in page.evaluate(SEALED)
    page.context.close()


SIDES = """(css) => { document.head.insertAdjacentHTML('beforeend', '<style>' + css + '</style>');
  const box = (id, t) => `<div class="side" id="${id}"><span class="k">Deck</span>` +
    `<span class="v">${t}</span></div>`;
  document.body.innerHTML = '<div class="card" style="width:640px"><div class="sides">' + box('a', 'Opt') +
    box('b', 'A long deck name that takes several lines in its half of the card '.repeat(3)) +
    '</div></div>';
  const [a, b] = ['a', 'b'].map((id) => document.getElementById(id).getBoundingClientRect());
  return {beside: Math.abs(a.top - b.top) < 1 && a.left < b.left, a: a.height, b: b.height}; }"""


def test_two_deck_boxes_side_by_side_leave_no_empty_space(pages) -> None:
    source = (STATIC / "cards" / "compare-card.html").read_text("utf-8")
    css = re.search(r"<style>(.*?)</style>", source, re.S).group(1)
    page = pages("/guide", 800)
    page.goto("about:blank")
    got = page.evaluate(SIDES, css)
    assert got["beside"] and abs(got["a"] - got["b"]) < 1, got
    page.context.close()


FIRST = """() => { const x = document.querySelector('.mtgbox:not([hidden])');
  const shown = (q) => [...x.querySelectorAll(q)].filter((e) => e.getClientRects().length).length;
  return [shown('[data-pane]'), shown('[role=tab]'), shown('[data-pane-btn]')]; }"""


@pytest.mark.parametrize(
    ("path", "want"),
    [
        ("/decks/42/export", [1, 4, 1]),
        ("/collection?add=1", [1, 2, 1]),
        ("/collection?add=import", [1, 2, 1]),
        ("/lists/custom?new=1", [1, 2, 0]),
    ],
)
def test_a_box_opens_on_one_pane_before_its_script_runs(pages, path: str, want: list[int]) -> None:
    page = pages("/guide", 360)
    page.route(re.compile(r"/static/(deck|collection|lists)\.js"), lambda r: r.abort())
    page.goto(page.url.split("/guide")[0] + path, wait_until="domcontentloaded")
    page.wait_for_load_state("load")
    assert page.evaluate(FIRST) == want
    page.unroute_all()
    reload_page(page)
    assert page.evaluate(FIRST) == want
    page.context.close()
