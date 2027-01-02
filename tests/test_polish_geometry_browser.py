from __future__ import annotations

import re

import pytest

from .test_editor_browser import PNG
from .test_overflow_sweep_browser import MEASURE, _seed, server  # noqa: F401
from .test_printing_picker_browser import Server
from .test_scan_browser import _chromium_path
from .waits import open_page

pytest.importorskip("playwright")

RECT = (
    "e => { const r = e.getBoundingClientRect();"
    " return [r.left, r.top, r.right, r.bottom, r.height].map(Math.round); }"
)
DOTS = """e => [...e.children].map(c => { const r = c.getBoundingClientRect(), p = e.getBoundingClientRect();
  const was = c.previousElementSibling, b = getComputedStyle(was || c, was ? '::after' : '::before');
  const w = parseFloat(b.width) || 0;
  const dl = was ? was.getBoundingClientRect().right + parseFloat(b.marginLeft) : r.left;
  const clip = (getComputedStyle(e).clipPath.match(/inset\\(.*?([\\d.]+)(px|rem)?\\)/) || [])[1];
  const CHIP = '.ui-cap, .ui-chip, .ui-lbl, .btn, .btn-plain';
  return { left: Math.round(r.left), right: Math.round(r.right), top: Math.round(r.top),
    line: Math.round(p.left + (clip ? parseFloat(clip) : 0)), dot: b.content.includes('·'),
    chip: c.matches(CHIP) || [...c.children].some(k => k.matches(CHIP)),
    dotLeft: Math.round(dl), dotRight: Math.round(dl + w) }; })"""


def _exe() -> str | None:
    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    return exe


def _open(p, exe, srv: Server, sid: str, width: int, *, dark: bool = False):
    browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
    kw = {"has_touch": True, "is_mobile": True} if width < 900 else {}
    ctx = browser.new_context(
        viewport={"width": width, "height": 900}, color_scheme="dark" if dark else "light", **kw
    )
    ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": srv.base}])
    ctx.route(
        re.compile(r"https://cards\.scryfall\.io/.*"),
        lambda route: route.fulfill(status=200, content_type="image/png", body=PNG),
    )
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    return browser, page, errors


def _muted(page) -> str:
    return page.evaluate(
        "() => { const s = document.createElement('span'); s.className = 'muted'; document.body.append(s);"
        " const c = getComputedStyle(s).color; s.remove(); return c; }"
    )


def _no_dangling_dot(page, sel: str) -> None:
    lines = page.locator(sel)
    assert lines.count() >= 1, sel
    for i in range(lines.count()):
        kids = lines.nth(i).evaluate(DOTS)
        assert len(kids) >= 2 and not kids[0]["dot"], (sel, kids)
        assert all(k["dot"] == (not k["chip"]) for k in kids[1:]), (sel, kids)
        for prev, k in zip(kids, kids[1:], strict=False):
            if k["top"] > prev["top"]:
                assert abs(k["left"] - k["line"]) <= 1, (sel, kids)
            else:
                assert prev["right"] <= k["dotLeft"] and k["dotRight"] <= k["left"], (sel, kids)


@pytest.mark.parametrize("width", [412, 1280])
def test_the_deck_page_banner_list_and_tools_line_up(server: Server, width: int) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    sid, _pending = _seed(server)
    server.ark.votes[("someone-else", 300042)] = 1
    for row in server.ark.decks[42]["cards"]:
        row["card"].pop("prices", None)
    exe = _exe()
    with sync_playwright() as p:
        browser, page, errors = _open(p, exe, server, sid, width, dark=width == 412)
        open_page(page, f"{server.base}/decks/42?view=list", idle=False)
        page.locator("ul.rows .row .name").first.wait_for(timeout=10_000)
        page.locator(".statctl[aria-label=Colors] button").first.wait_for(state="attached", timeout=10_000)
        assert page.evaluate(MEASURE) == []
        soc = page.locator(".banner .social .soc[data-social=vote]")
        n, heart, chip = (
            soc.locator("b.n").evaluate(RECT),
            soc.locator("svg").first.evaluate(RECT),
            soc.evaluate(RECT),
        )
        mid = lambda r: (r[1] + r[3]) / 2  # noqa: E731
        assert abs(mid(n) - mid(heart)) <= 1, (n, heart)
        if width >= 600:
            assert abs(mid(n) - mid(chip)) <= 1.5, (n, chip)
        est = page.locator(".banner .unpriced")
        assert est.inner_text() == "Not priced yet"
        assert est.evaluate("e => getComputedStyle(e).color") == "rgba(255, 255, 255, 0.72)" != _muted(page)
        assert "–" not in est.locator("xpath=..").inner_text()
        xs = page.evaluate(
            "() => [...document.querySelectorAll('ul.rows .row .name')].map(n =>"
            " Math.round(n.getBoundingClientRect().left - n.closest('.row').getBoundingClientRect().left))"
        )
        assert len(xs) >= 6 and len(set(xs)) == 1, xs
        qs = page.locator("ul.rows .row.brew .n .q")
        if qs.count():
            assert qs.first.evaluate("e => getComputedStyle(e).textAlign") == "right"
        assert page.locator(".toolbar .hint").count() == 0
        bar, pie, lands = (
            page.locator(".statctl[aria-label=Colors] button").nth(i).evaluate(RECT) for i in range(3)
        )
        assert 0 <= pie[0] - bar[2] <= 6 and bar[1] == pie[1] and bar[4] == pie[4], (bar, pie)
        assert lands[0] - pie[2] >= (pie[0] - bar[2]) + 6, (pie, lands)
        if width >= 1280:
            undo = page.locator(".histtools button").first
            undo.evaluate("e => { e.hidden = false; }")
            select = page.locator("button.pickstart").first
            style = (
                "e => { const c = getComputedStyle(e);"
                " return [c.borderStyle, c.borderWidth, Math.round(e.getBoundingClientRect().height)]; }"
            )
            assert undo.evaluate(style) == select.evaluate(style) and undo.evaluate(style)[0] == "solid", (
                undo.evaluate(style),
                select.evaluate(style),
            )
        assert errors == []
        browser.close()


def test_the_goldfish_facts_never_dangle_a_dot(server: Server) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    sid, _pending = _seed(server)
    exe = _exe()
    with sync_playwright() as p:
        browser, page, errors = _open(p, exe, server, sid, 412)
        open_page(page, f"{server.base}/decks/42/goldfish")
        _no_dangling_dot(page, ".gf-intro.ui-dots")
        assert errors == []
        browser.close()


@pytest.mark.parametrize("view", ["grid", "list"])
def test_binder_tags_tiles_and_clear_filters(server: Server, view: str) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    sid, _pending = _seed(server)
    exe = _exe()
    with sync_playwright() as p:
        browser, page, errors = _open(p, exe, server, sid, 412)
        open_page(page, f"{server.base}/collection?view={view}")
        assert page.evaluate(MEASURE) == []
        pills = page.locator(".pill.tag")
        assert pills.count() >= 2
        long_one = [i for i in range(pills.count()) if len(pills.nth(i).inner_text()) > 30]
        assert long_one, [pills.nth(i).inner_text() for i in range(pills.count())]
        for i in long_one:
            pill = pills.nth(i)
            rect, card = pill.evaluate(RECT), pill.locator("xpath=ancestor::li[1]").evaluate(RECT)
            assert rect[0] >= card[0] and rect[2] <= card[2], (rect, card)
            text = pill.locator(".t")
            assert text.evaluate(
                "e => e.scrollWidth <= e.clientWidth && e.scrollHeight <= e.clientHeight + 1"
            )
            assert text.evaluate("e => getComputedStyle(e).textOverflow") != "ellipsis"
        for clear in page.locator(".sp-clear").all():
            assert clear.evaluate("e => e.hidden && !e.offsetParent")
        if view == "grid":
            acts = page.evaluate(
                "() => [...document.querySelectorAll('ul.collgrid > li .act')].slice(0, 4)"
                ".map(a => Math.round(a.getBoundingClientRect().top))"
            )
            assert len(acts) == 4 and acts[0] == acts[1] and acts[2] == acts[3], acts
            short = page.locator("ul.collgrid > li", has_text="Sol Ring").first
            kebab, name = (short.locator(f".nm .{part}").first.evaluate(RECT) for part in ("kebab", "name"))
            assert kebab[1] < name[3] and kebab[3] > name[1] and kebab[0] >= name[2], (kebab, name)
            long = page.locator("ul.collgrid > li", has_text="Aesi, Tyrant").first
            kebab, name = (long.locator(f".nm .{part}").first.evaluate(RECT) for part in ("kebab", "name"))
            assert name[3] <= kebab[1] <= name[3] + 8, (kebab, name)
        assert errors == []
        browser.close()


def test_watchlist_pills_and_facts_line(server: Server) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    sid, _pending = _seed(server)
    exe = _exe()
    with sync_playwright() as p:
        browser, page, errors = _open(p, exe, server, sid, 412)
        open_page(page, f"{server.base}/watchlist")
        assert page.evaluate(MEASURE) == []
        pills = page.locator(".w-t .sub .ui-lbl")
        assert pills.count() >= 1
        for pill in pills.all():
            rect = pill.evaluate(RECT)
            assert rect[4] <= 26 and pill.evaluate("e => e.scrollWidth <= e.clientWidth"), rect
            if "±" in pill.inner_text():
                assert pill.get_attribute("title", timeout=1000).startswith("Moves more than")
        _no_dangling_dot(page, ".w-status.ui-dots")
        totals = re.findall(r"Together [^<]*", page.content())
        assert totals and all(re.fullmatch(r"Together \$[\d,.]+ today", t) for t in totals), totals
        assert errors == []
        browser.close()


def test_report_capsules_and_facts_admin_line_and_the_deck_count(server: Server) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    sid, _pending = _seed(server)
    exe = _exe()
    with sync_playwright() as p:
        browser, page, errors = _open(p, exe, server, sid, 412)
        open_page(page, f"{server.base}/history/reports/r1")
        assert page.evaluate(MEASURE) == []
        assert page.locator("main a.ui-back").count() == 1
        caps = [a.evaluate(RECT) for a in page.locator(".rv-acts > a.btn, .rv-acts > details").all()]
        assert len(caps) == 3, caps
        for a, b in zip(caps, caps[1:], strict=False):
            if a[1] == b[1]:
                assert b[0] - a[2] in (7, 8), (a, b)
        _no_dangling_dot(page, ".wdg .det .tx.ui-dots")
        assert (
            page.locator(".wdg .det .tx.ui-dots").first.evaluate("e => getComputedStyle(e).display") == "flex"
        )
        open_page(page, f"{server.base}/decks")
        page.evaluate("() => { document.getElementById('decks-bulk-move').hidden = false; }")
        sentence = page.locator("#decks-bulk-move .body p").evaluate(RECT)
        field = page.locator("#decks-bulk-move .body .tree .nm").first.evaluate(RECT)
        assert field[1] - sentence[3] >= 10, (sentence, field)
        assert page.locator("#decks-total").inner_text().replace("\xa0", " ") == "5 decks · 2 in folders"
        open_page(page, f"{server.base}/")
        page.wait_for_selector(".home-decks .list-head h2 .ui-sub")
        assert page.locator(".home-decks .list-head h2").inner_text().replace("\xa0", " ") == "My decks 5"
        open_page(page, f"{server.base}/scan")
        badge = page.locator("#list-badge")
        assert badge.inner_text() == "0" and "warn" not in (badge.get_attribute("class") or "").split()
        assert badge.evaluate("e => getComputedStyle(e).backgroundColor") != page.evaluate(
            "() => { const b = document.createElement('b'); b.style.background = 'var(--orange)';"
            " document.body.append(b); const c = getComputedStyle(b).backgroundColor; b.remove(); return c; }"
        )
        assert errors == []
        browser.close()


def test_the_admin_overview_facts_line_at_desktop_width(server: Server) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    sid, _pending = _seed(server)
    exe = _exe()
    with sync_playwright() as p:
        browser, page, errors = _open(p, exe, server, sid, 1280)
        open_page(page, f"{server.base}/admin")
        _no_dangling_dot(page, ".wdg .det .ui-dots")
        listing_row = server.ark._listing_row

        def row(d):
            r = listing_row(d)
            if d["id"] != 42:
                r["tags"] = [*r["tags"], {"id": 99, "name": "a tag far too long for its box " * 6}]
            return r

        server.ark._listing_row = row
        open_page(page, f"{server.base}/decks?view=list")
        pills = page.locator("ul.decklist .tags .pill")
        assert pills.count() >= 2
        wrapped = 0
        for pill in pills.all():
            rect, row = pill.evaluate(RECT), pill.locator("xpath=ancestor::li[1]").evaluate(RECT)
            assert rect[0] >= row[0] and rect[2] <= row[2], (rect, row)
            assert pill.evaluate("e => e.scrollWidth <= e.clientWidth + 1"), rect
            if rect[4] > 26:
                wrapped += 1
        assert wrapped >= 1
        assert errors == []
        browser.close()


def test_a_chip_row_that_runs_out_of_room_fades_its_edge(server: Server) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    sid, _pending = _seed(server)
    exe = _exe()
    with sync_playwright() as p:
        browser, page, errors = _open(p, exe, server, sid, 412)
        open_page(page, f"{server.base}/watchlist")
        nav = page.locator("nav.ui-chips").first
        assert nav.evaluate("n => n.scrollWidth > n.clientWidth + 1"), "the chips run out of room at 412"
        page.wait_for_function("() => document.querySelector('nav.ui-chips').classList.contains('more-end')")
        assert nav.evaluate(
            "n => getComputedStyle(n).maskImage || getComputedStyle(n).webkitMaskImage"
        ) not in (
            "none",
            "",
        )
        assert not nav.evaluate("n => n.classList.contains('more-start')")
        nav.evaluate("n => { n.scrollLeft = n.scrollWidth; }")
        page.wait_for_function(
            "() => { const n = document.querySelector('nav.ui-chips');"
            " return n.classList.contains('more-start') && !n.classList.contains('more-end'); }"
        )
        assert errors == []
        browser.close()
