from __future__ import annotations

import pytest

from .test_confirm_0fe1_browser import BADGE, ICON_BUTTONS, SEG_NATURAL, _ctx, _goto, site  # noqa: F401
from .test_overflow_sweep_browser import server  # noqa: F401
from .test_suggest_browser import Server
from .waits import redrawn

pytest.importorskip("playwright")


CHART_LABELS = """() => {
  const out = [];
  const cut = (a, b) => Math.min(a.right, b.right) - Math.max(a.left, b.left) > 0.5 &&
    Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 0.5;
  let n = 0;
  for (const s of document.querySelectorAll('.chart svg')) {
    if (!s.getClientRects().length) continue;
    n++;
    const ch = s.closest('.chart'), box = s.closest('.chart-scroll'), sr = s.getBoundingClientRect();
    const br = box.getBoundingClientRect(), from = br.left - box.scrollLeft;
    const cr = {left: from, right: from + box.scrollWidth}, pr = ch.getBoundingClientRect();
    const way = getComputedStyle(box).overflowX;
    if (box.scrollWidth > box.clientWidth + 1 && way !== 'auto' && way !== 'scroll')
      out.push('a wide chart does not scroll');
    if (br.left < pr.left - 1 || br.right > pr.right + 1 || br.right > innerWidth + 1)
      out.push('the box of a chart leaves its panel');
    const title = ch.querySelector('h3').textContent.trim();
    const ts = [...s.querySelectorAll('text')].filter(t => getComputedStyle(t).display !== 'none' &&
      t.getClientRects().length);
    const rs = ts.map(t => t.getBoundingClientRect());
    const body = parseFloat(getComputedStyle(ch).fontSize);
    for (let i = 0; i < ts.length; i++) {
      const r = rs[i], name = title + ': "' + ts[i].textContent + '"';
      for (let j = i + 1; j < ts.length; j++)
        if (cut(r, rs[j])) out.push(name + ' runs into "' + ts[j].textContent + '"');
      if (r.left < sr.left - 1 || r.right > sr.right + 1 || r.top < sr.top - 1 || r.bottom > sr.bottom + 1)
        out.push(name + ' runs out of its chart');
      if (r.left < cr.left - 1 || r.right > cr.right + 1)
        out.push(name + ' is cut at the edge');
      const px = parseFloat(getComputedStyle(ts[i]).fontSize) * ts[i].getScreenCTM().a;
      if (px > body + 0.5) out.push(name + ' is ' + Math.round(px) + 'px beside ' + body + 'px words');
      if (px < body - 0.5) out.push(name + ' is ' + px.toFixed(1) + 'px beside ' + body + 'px words');
    }
    if (s.querySelector('rect.col'))
      for (const t of s.querySelectorAll('text.v'))
        if (getComputedStyle(t).display === 'none')
          out.push(title + ': the column value "' + t.textContent + '" is left out');
    const axis = s.querySelector('line.axis');
    if (axis) {
      const ar = axis.getBoundingClientRect();
      ts.forEach((t, i) => {
        if (t.classList.contains('x') && rs[i].top < ar.bottom + 1)
          out.push(title + ': "' + t.textContent + '" sits on the axis line');
      });
    }
  }
  if (!n) out.push('no chart shown');
  return out;
}"""

CHART_PLACES = [
    ("320", 320, False, None),
    ("320 root", 320, True, None),
    ("320 text", 320, False, "text"),
    ("320 browser", 320, False, "browser"),
    ("412 root", 412, True, None),
    ("412 text", 412, False, "text"),
    ("1024 root", 1024, True, None),
    ("1024", 1024, False, None),
    ("900", 900, False, None),
    ("900 root", 900, True, None),
    ("717", 717, False, None),
    ("1280", 1280, False, None),
    ("1440", 1440, False, None),
]


@pytest.mark.parametrize("place", CHART_PLACES, ids=[p[0] for p in CHART_PLACES])
def test_the_report_charts_labels_hold_together_at_every_text_size(
    server: Server,  # noqa: F811
    site,  # noqa: F811
    place: tuple,
) -> None:
    from playwright.sync_api import sync_playwright

    exe, sid, _ = site
    tag, width, root, zoom = place
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        ctx = _ctx(browser, server, sid, width, root=root)
        page = ctx.new_page()
        _goto(page, server, "/history/reports/r1", zoom)
        page.evaluate("() => document.querySelectorAll('details').forEach(d => { d.open = true; })")
        redrawn(page)
        problems = page.evaluate(CHART_LABELS)
        ctx.close()
        browser.close()
    assert problems == [], f"@{tag}\n" + "\n".join(problems)


SEG_FITS = """() => {
  const natural = SEG_NATURAL_JS;
  const out = [];
  for (const s of document.querySelectorAll('.hubseg')) {
    const kids = [...s.children].filter(k => k.getClientRects().length &&
      getComputedStyle(k).position !== 'absolute');
    if (kids.length < 2) continue;
    const tops = new Set(kids.map(k => Math.round(k.getBoundingClientRect().top / 4)));
    if (tops.size < 2) continue;
    const m = natural(s), sum = m.sum + m.gap * (m.n - 1);
    if (sum <= m.room)
      out.push((s.getAttribute('aria-label') || s.className) + ' (' + kids.map(k => k.textContent.trim())
        .join('|') + ') takes ' + tops.size + ' rows where its parts fit one (' + Math.round(sum) + ' of ' +
        Math.round(m.room) + ' px)');
  }
  return out;
}""".replace("SEG_NATURAL_JS", SEG_NATURAL)


def test_a_switch_whose_parts_fit_one_row_keeps_to_it(server: Server, site) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    exe, sid, _ = site
    problems: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        for tag, width in (("320", 320), ("360", 360)):
            ctx = _ctx(browser, server, sid, width)
            page = ctx.new_page()
            for path in ("/watchlist", "/collection", "/collection/lists", "/scan"):
                _goto(page, server, path)
                problems += [f"{path} @{tag}: {f}" for f in page.evaluate(SEG_FITS)]
            ctx.close()
        ctx = _ctx(browser, server, sid, 900)
        page = ctx.new_page()
        _goto(page, server, "/decks/new", "browser")
        problems += [f"/decks/new @900 browser: {f}" for f in page.evaluate(SEG_FITS)]
        ctx.close()
        browser.close()
    assert problems == [], "\n".join(problems)


BADGE_ROOM = """() => {
  const nb = document.querySelector('.tabbar > a .nb');
  const bar = nb.closest('.tabbar'), svg = nb.closest('a').querySelector('svg');
  const b = nb.getBoundingClientRect(), r = bar.getBoundingClientRect(), i = svg.getBoundingClientRect();
  const ox = Math.max(0, Math.min(b.right, i.right) - Math.max(b.left, i.left));
  const oy = Math.max(0, Math.min(b.bottom, i.bottom) - Math.max(b.top, i.top));
  return { room: b.top - r.top, h: b.height, ih: i.height, cover: ox * oy / (i.width * i.height) };
}"""


@pytest.mark.parametrize("waiting", [15, 120])
def test_the_tab_bar_count_keeps_room_under_the_bar_and_its_size_under_any_zoom(
    server: Server,  # noqa: F811
    site,  # noqa: F811
    waiting: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from playwright.sync_api import sync_playwright

    from mtg_gateway import theme

    monkeypatch.setattr(theme, "WAITING_COUNT", lambda sub: waiting)
    exe, sid, _ = site
    problems: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        for tag, width, root, zoom in (
            ("412", 412, False, None),
            ("412 root", 412, True, None),
            ("412 text", 412, False, "text"),
            ("320 text", 320, False, "text"),
            ("320 root", 320, True, None),
        ):
            ctx = _ctx(browser, server, sid, width, root=root)
            page = ctx.new_page()
            _goto(page, server, "/precons", zoom)
            m = page.evaluate(BADGE_ROOM)
            if m["room"] < 2.5:
                problems.append(f"@{tag}: the count is {m['room']:.1f}px under the bar's edge")
            if m["h"] > max(18.5, 0.6 * m["ih"]):
                problems.append(f"@{tag}: the count is {m['h']:.1f}px tall")
            if m["cover"] > 0.25:
                problems.append(f"@{tag}: the count covers {100 * m['cover']:.0f}% of the icon")
            problems += [f"@{tag}: {f}" for f in page.evaluate(BADGE, False)]
            ctx.close()
        browser.close()
    assert problems == [], "\n".join(problems)


LOCKS = """() => [...document.querySelectorAll('form.guarded button[data-guard] .lk svg')]
  .filter(s => s.getClientRects().length).map(s => {
    const b = s.closest('button');
    return { icon: s.getBoundingClientRect().height, text: parseFloat(getComputedStyle(b).fontSize) };
  })"""


def test_a_guarded_buttons_lock_grows_with_its_words(server: Server, site) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    exe, sid, pending = site
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        sizes = {}
        for root in (False, True):
            ctx = _ctx(browser, server, sid, 412, root=root)
            page = ctx.new_page()
            _goto(page, server, f"/proposals/{pending}")
            sizes[root] = page.evaluate(LOCKS)
            ctx.close()
        browser.close()
    assert sizes[False] and sizes[True], sizes
    for s in sizes[False]:
        assert 13.5 <= s["icon"] <= s["text"] + 0.5, sizes
    for s in sizes[True]:
        assert s["icon"] >= 0.8 * s["text"], sizes


SMALL_ICONS = """() => [...document.querySelectorAll(
    'button, .btn, [role=tab], [role=button], summary, label')]
  .filter(b => b.getClientRects().length && b.textContent.trim())
  .flatMap(b => [...b.querySelectorAll(':scope > svg.i')].map(i => [
    b.textContent.trim().replace(/\\s+/g, ' '), i.getBoundingClientRect().height,
    parseFloat(getComputedStyle(b).fontSize)]))
  .filter(([, h, fs]) => h > 0 && h < 0.85 * fs - 0.5)
  .map(([t, h, fs]) => t + ': ' + h.toFixed(1) + 'px icon beside ' + fs + 'px words')"""


@pytest.mark.parametrize("zoom", [None, "text"], ids=["root", "text"])
def test_a_buttons_icon_grows_with_its_words(server: Server, site, zoom) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    exe, sid, _ = site
    problems: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        for path in ("/decks/new", "/account", "/collection/lists", "/collection", "/history/reports/r1"):
            ctx = _ctx(browser, server, sid, 320, root=zoom is None)
            page = ctx.new_page()
            _goto(page, server, path, zoom)
            problems += [f"{path}: {f}" for f in page.evaluate(SMALL_ICONS)]
            ctx.close()
        browser.close()
    assert problems == [], "\n".join(problems)


def test_the_profile_pictures_upload_button_is_centred(server: Server, site) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    exe, sid, _ = site
    problems: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        for tag, width, root, zoom, app in (
            ("412 app text", 412, False, "text", True),
            ("360 text", 360, False, "text", False),
            ("320 root", 320, True, None, False),
        ):
            ctx = _ctx(browser, server, sid, width, root=root, app=app)
            page = ctx.new_page()
            for path in ("/account/details/profile", "/account/details"):
                _goto(page, server, path, zoom)
                problems += [f"{path} @{tag}: {f}" for f in page.evaluate(ICON_BUTTONS)]
            ctx.close()
        browser.close()
    assert problems == [], "\n".join(problems)


def test_an_icon_button_shown_after_the_page_loaded_is_centred(server: Server, site) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    exe, sid, _ = site
    problems: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        for path, zoom, root, show in (
            ("/decks/42", None, True, "() => document.querySelector('[data-box-open=delete]').click()"),
            ("/precons", None, True, "() => document.querySelector('.spanel .sp-open').click()"),
            (
                "/history/reports/r1",
                "browser",
                False,
                "() => document.querySelectorAll('details').forEach(d => { d.open = true; })",
            ),
        ):
            ctx = _ctx(browser, server, sid, 320, root=root)
            page = ctx.new_page()
            _goto(page, server, path, zoom)
            page.evaluate(show)
            redrawn(page)
            problems += [f"{path}: {f}" for f in page.evaluate(ICON_BUTTONS)]
            ctx.close()
        browser.close()
    assert problems == [], "\n".join(problems)


SMALL_CHEVRONS = """() => {
  const out = [];
  for (const el of document.querySelectorAll('summary, .disc')) {
    if (!el.getClientRects().length) continue;
    const a = getComputedStyle(el, '::after');
    if (a.content === 'none' || a.borderRightStyle !== 'solid') continue;
    const w = parseFloat(a.width), fs = parseFloat(getComputedStyle(el).fontSize);
    if (w > 0 && w < 0.3 * fs - 0.5)
      out.push(el.textContent.trim().slice(0, 30) + ': ' + w.toFixed(1) + 'px chevron beside ' + fs +
        'px words');
  }
  for (const inp of document.querySelectorAll('input[type=search], input[type=text]')) {
    const b = inp.nextElementSibling;
    if (!b || !b.matches('button') || !inp.getClientRects().length) continue;
    const ih = inp.getBoundingClientRect().height, bh = b.getBoundingClientRect().height;
    if (Math.abs(ih - bh) > 2) out.push('#' + inp.id + ': ' + Math.round(ih) + 'px box beside a ' +
      Math.round(bh) + 'px button');
  }
  return out;
}"""


@pytest.mark.parametrize("zoom", [None, "text"], ids=["root", "text"])
def test_a_folds_chevron_and_a_search_button_grow_with_the_words(server: Server, site, zoom) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    exe, sid, _ = site
    problems: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        for path in ("/collection", "/history/reports/r1", "/decks"):
            ctx = _ctx(browser, server, sid, 320, root=zoom is None)
            page = ctx.new_page()
            _goto(page, server, path, zoom)
            problems += [f"{path}: {f}" for f in page.evaluate(SMALL_CHEVRONS)]
            ctx.close()
        browser.close()
    assert problems == [], "\n".join(problems)
