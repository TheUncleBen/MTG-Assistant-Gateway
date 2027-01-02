from __future__ import annotations

import time
from pathlib import Path

import pytest

from .test_admin_pages import MODEL
from .test_admin_pages import seed as seed_admin
from .test_lists_browser import _seed as _lists
from .test_overflow_sweep_browser import _seed, server  # noqa: F401
from .test_printing_picker_browser import _open_picker
from .test_printing_picker_browser import _server as picker_server
from .test_scan_browser import _chromium_path
from .test_scan_layout_browser import ITEMS
from .test_suggest_browser import Server
from .test_text_zoom_browser import ROOT_200
from .waits import open_page, poll, redrawn, resize, sized

pytest.importorskip("playwright")

MEMBER = "alexandria_winterbourne"
LONG_MEMBER = "alexandriawinterbournecastellanosvonhohenheim"
PICTURE = (
    "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='146' height='204'%3E"
    "%3Crect width='146' height='204'/%3E%3C/svg%3E"
)


@pytest.fixture(scope="module")
def chromium():
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        yield browser
        browser.close()


def _tab(browser, base: str, sid: str, width: int, height: int = 860, **kw):
    ctx = browser.new_context(viewport={"width": width, "height": height}, **kw)
    ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": base}])
    return ctx.new_page()


def _large(page) -> None:
    page.evaluate(ROOT_200)
    redrawn(page)


@pytest.mark.parametrize("width", [390, 1280])
@pytest.mark.parametrize("by", ["click", "keyboard"])
def test_escape_closes_the_open_list_and_leaves_the_printings(
    chromium, tmp_path: Path, width: int, by: str
) -> None:
    s = picker_server(tmp_path)
    try:
        page = _tab(chromium, s.base, s.sign_in_and_link(), width)
        open_page(page, f"{s.base}/decks/42?view=text")
        _open_picker(page, page.locator(".deckview .row[data-card='Sol Ring'][data-zone='main']"))
        sort = page.locator(".printpick .msel-btn[aria-label='Sort by']")
        if not sort.is_visible():
            page.locator(".printpick .ppfiltbtn").click()
        if by == "click":
            sort.click()
        else:
            sort.focus()
            page.keyboard.press("Enter")
        page.locator(".msel-list [role=option]").first.wait_for()
        page.keyboard.press("Escape")
        page.locator(".msel-list").wait_for(state="detached")
        assert page.locator(".printpick.open").count() == 1
        page.keyboard.press("Escape")
        page.locator(".printpick.open").wait_for(state="detached")
        page.context.close()
    finally:
        s.stop()


LINES = """() => { const bar = document.querySelector('.spanel .rbar');
  const kids = [...bar.children].filter(k => !k.matches('.brk, .brka') && k.getBoundingClientRect().width > 0)
    .map(k => [k.getBoundingClientRect(), k.matches('.cnt') ? 'count' : k.matches('.cnt + .btn') ? 'select'
      : k.matches('.g.sort') ? 'sort' : 'switch']).sort((a, b) => a[0].top - b[0].top);
  const lines = [];
  for (const [r, name] of kids) { const line = lines.find(l => r.top < l.bottom - 1);
    if (line) { line.names.push(name); line.wide += r.width; }
    else lines.push({bottom: r.bottom, names: [name], wide: r.width}); }
  return {layout: [...bar.classList].find(c => /^rb-(one|two|three|four|five|six)$/.test(c)),
    room: bar.clientWidth, lines: lines.map(l => l.names.sort().join('+')), wide: lines.map(l => l.wide),
    over: document.documentElement.scrollWidth - innerWidth}; }"""
BARS = ["/decks?view=grid", "/collection", "/cards?q=sol", "/browse", "/browse?tab=precons", "/watchlist"]


def test_the_results_bar_uses_two_lines_wherever_they_fit(chromium, server) -> None:  # noqa: F811
    sid, _ = _seed(server)
    server.app.state.gateway.decks.archidekt_budget.per_window = 100_000
    page = _tab(chromium, server.base, sid, 1280)
    seen: set[str] = set()
    bad = []
    for path in BARS:
        resize(page, {"width": 1280, "height": 860})
        open_page(page, f"{server.base}{path}")
        if not page.locator(".spanel .rbar").count():
            continue
        _large(page)
        for width in (620, 673, 720, 760, 800, 850, 900, 1000):
            resize(page, {"width": width, "height": 860})
            got = page.evaluate(LINES)
            seen.add(str(got["layout"]))
            print(path, width, got)
            if got["over"] > 0:
                bad.append((path, width, got))
            apart = got["lines"][:2] == ["count", "select"] and sum(got["wide"][:2]) + 8 > got["room"]
            if any("select" in x for x in got["lines"]) and not (apart or "count+select" in got["lines"][0]):
                bad.append((path, width, got))
            if got["layout"] == "rb-six" and len(got["lines"]) > 2:
                pairs = [a + b for a, b in zip(got["wide"], got["wide"][1:], strict=False)]
                if min(pairs) + 8 * 3 < got["room"]:
                    bad.append((path, width, got))
            if path == BARS[0] and 720 <= width <= 800:
                assert got["layout"] in ("rb-three", "rb-four", "rb-five", "rb-six"), (width, got)
    assert not bad, bad
    assert "rb-six" in seen, seen
    page.context.close()


@pytest.mark.parametrize("path", ["/lists/custom", "/lists/templates"])
def test_the_lists_page_stays_where_it_was_scrolled_to(chromium, server, path: str) -> None:  # noqa: F811
    sid, _ = _seed(server)
    page = _tab(chromium, server.base, sid, 320, 700, reduced_motion="reduce")
    held: list = []
    page.route("**/lists/api/counts*", lambda r: held.append(r))
    open_page(page, f"{server.base}{path}", idle=False)
    poll(page, lambda: bool(held))
    seen = "() => { const n = document.querySelector('.lp-tabs').getBoundingClientRect(), " + (
        "t = document.querySelector('.lp-tabs a[aria-current]').getBoundingClientRect();"
        " return t.left >= n.left - 1 && t.right <= n.right + 1; }"
    )
    assert page.evaluate(seen)
    page.evaluate("() => { document.querySelector('main').style.minHeight = '3000px'; scrollTo(0, 900); }")
    redrawn(page)
    for r in held:
        r.continue_()
    page.locator(".lp-tabs a .n").first.wait_for(state="attached")
    redrawn(page)
    assert page.evaluate("() => Math.round(scrollY)") == 900 and page.evaluate(seen)
    _large(page)
    assert page.evaluate("() => scrollY") > 700
    page.context.close()


def _connect(s, name: str) -> None:
    s.db.save_client("long-app", {"client_name": name, "redirect_uris": ["https://example.test/cb"]})
    s.db.note_assistant("user-1", "app:long-app", "long-app")
    s.db.save_token(
        "tok-long",
        kind="access",
        client_id="long-app",
        sub="user-1",
        scopes=["mtg"],
        resource=None,
        family="f-long",
        expires_at=int(time.time()) + 3600,
    )


NAMED = """name => [...document.querySelectorAll('.btn, button')]
 .filter(b => b.textContent.includes(name) && b.checkVisibility())
 .map(b => {
  const r = document.createRange(); r.selectNodeContents(b);
  const t = r.getBoundingClientRect(), q = b.getBoundingClientRect();
  return {text: b.textContent.trim(), out: t.left < q.left - 0.5 || t.right > q.right + 0.5,
    tall: r.getBoundingClientRect().bottom > q.bottom + 0.5,
    over: document.documentElement.scrollWidth - innerWidth}; })"""


@pytest.mark.parametrize("member", [MEMBER, LONG_MEMBER])
def test_a_long_name_stays_inside_its_button(chromium, server, member: str) -> None:  # noqa: F811
    sid, _ = _seed(server)
    seed_admin(server)
    server.db.upsert_user(
        "user-1", email="a@example.test", name=None, preferred_username="alice", groups=["mtg-admins"]
    )
    server.db.upsert_user("user-4", email="m@example.test", name=None, preferred_username=member, groups=[])
    for name in ("Ponder", "Cultivate", "Swamp", "Shock", "Duress", "Opt", "Bolt", "Dig", "Peek", "Snag"):
        server.db.put_card_model(name.lower(), name, MODEL, "user-4", 300)
    for _ in range(60):
        server.db.audit("card_added", sub="user-4", detail={"count": 3})
    _connect(server, member)
    page = _tab(chromium, server.base, sid, 1280)
    seen = set()
    for path in ("/admin/models", "/admin/activity", "/admin/users"):
        for width in (320, 390, 900, 1280):
            for large in (False, True):
                resize(page, {"width": width, "height": 860})
                open_page(page, f"{server.base}{path}")
                if page.locator(".glance-lbl").is_visible():
                    page.locator(".glance-lbl").click()
                if large:
                    _large(page)
                got = page.evaluate(NAMED, member)
                over = page.evaluate("() => document.documentElement.scrollWidth - innerWidth")
                assert over <= 0, (path, width, large, over)
                seen |= {(path, width) for _ in got}
                bad = [g for g in got if g["out"] or g["tall"] or g["over"] > 0]
                assert not bad, (path, width, large, bad)
    assert {("/admin/models", w) for w in (320, 390, 900, 1280)} <= seen, seen
    assert "/admin/activity" in {p for p, _ in seen}, seen
    page.context.close()


@pytest.mark.parametrize("large", [False, True])
def test_a_long_name_stays_inside_the_buttons_of_a_question(chromium, server, large: bool) -> None:  # noqa: F811
    sid, _ = _seed(server)
    _lists(server.ark)
    server.ark.account.templates["alice"][0]["name"] = LONG_MEMBER
    page = _tab(chromium, server.base, sid, 1280)
    for width in (320, 390, 700, 1280):
        resize(page, {"width": width, "height": 860})
        open_page(page, f"{server.base}/lists/templates")
        if large:
            _large(page)
        page.locator(".lp .ui-table .tr[data-row]").filter(has_text=LONG_MEMBER).locator(".kebab").click()
        page.locator(".ctxmenu [role=menuitem]", has_text="Delete…").click()
        page.locator("#tpl-del").wait_for(state="visible")
        redrawn(page)
        got = [g for g in page.evaluate(NAMED, LONG_MEMBER) if g["text"].startswith("Delete")]
        assert got, width
        assert not [g for g in got if g["out"] or g["tall"] or g["over"] > 0], (width, got)
    page.context.close()


def test_a_long_deck_name_stays_inside_the_undo_button(chromium, server) -> None:  # noqa: F811
    from mtg_gateway import pages

    sid, _ = _seed(server)
    undo = {"snapshot_id": "s1", "applied": ["a"], "after_at": 1, "deck_name": LONG_MEMBER}
    run = {"state": "applied", "applied": [], "failed": [], "not_sent": [], "undo": [undo]}
    body = pages._result_body(run, "x")
    page = _tab(chromium, server.base, sid, 320)
    open_page(page, f"{server.base}/proposals")
    page.evaluate("b => { document.querySelector('main').innerHTML = b; }", body)
    for large in (False, True):
        if large:
            _large(page)
        got = page.evaluate(NAMED, LONG_MEMBER)
        assert len(got) == 1 and not (got[0]["out"] or got[0]["tall"] or got[0]["over"] > 0), (large, got)
    page.context.close()


STEPPER = """() => { const s = document.querySelector('#result .ui-step'), b = s.getBoundingClientRect();
  const i = s.querySelector('input'); i.value = '999';
  const c = document.createElement('canvas').getContext('2d'); c.font = getComputedStyle(i).font;
  return {parts: [...s.children].map(k => { const r = k.getBoundingClientRect();
      return [r.width, r.left >= b.left - 0.5 && r.right <= b.right + 0.5]; }),
    number: c.measureText('999').width <= i.clientWidth, img: !!document.querySelector('#result img')}; }"""


@pytest.mark.parametrize("width", [320, 344, 360, 412])
def test_the_scan_results_quantity_buttons_are_whole(chromium, tmp_path: Path, width: int) -> None:
    s = Server(tmp_path)
    s.start()
    try:
        page = _tab(chromium, s.base, s.sign_in(), width, is_mobile=True, has_touch=True)
        open_page(page, f"{s.base}/scan", idle=False)
        page.wait_for_function("() => window.__scan && window.__scan.showTab")
        for large in (False, True):
            if large:
                _large(page)
            page.evaluate(
                "(src) => { window.__scan.state.pending = {status: 'exact', quantity: 1, card: {"
                " name: 'Sol Ring', set: 'cmr', collector_number: '472', scryfall_id: 'x', finishes: [],"
                " image_small: src, image: src, image_normal: src}}; window.__scan.showTab('camera'); }",
                PICTURE,
            )
            redrawn(page)
            got = page.evaluate(STEPPER)
            assert got["img"] and got["number"], got
            assert all(
                inside and wide >= (44 if k != 1 else 1) for k, (wide, inside) in enumerate(got["parts"])
            ), got
        page.context.close()
    finally:
        s.stop()


def test_focus_comes_back_to_the_row_after_a_quantity_step(chromium, tmp_path: Path) -> None:
    s = Server(tmp_path)
    s.start()
    try:
        page = _tab(chromium, s.base, s.sign_in(), 1280)
        open_page(page, f"{s.base}/scan", idle=False)
        page.wait_for_function("() => window.__scan && window.__scan.showTab")
        for key, steps in (("Enter", 1), ("Shift+F10", 1), ("Enter", 0)):
            page.evaluate(ITEMS)
            page.locator("ul.items > li .kebab").first.focus()
            page.keyboard.press(key)
            page.locator(".ctxmenu.scan-menu").wait_for()
            for _ in range(steps):
                page.locator(".ctxmenu.scan-menu button[aria-label*='ore']").first.click()
            page.keyboard.press("Escape")
            page.locator(".ctxmenu.scan-menu").wait_for(state="detached")
            assert page.evaluate("() => window.__scan.state.items[0].quantity") == 2 + steps
            assert page.evaluate(
                "() => document.activeElement === document.querySelector('ul.items > li .kebab')"
            ), (key, steps)
        page.context.close()
    finally:
        s.stop()


def test_focus_stays_in_the_list_after_a_scanned_card_is_removed(chromium, tmp_path: Path) -> None:
    s = Server(tmp_path)
    s.start()
    try:
        page = _tab(chromium, s.base, s.sign_in(), 1280)
        open_page(page, f"{s.base}/scan", idle=False)
        page.wait_for_function("() => window.__scan && window.__scan.showTab")
        page.evaluate(ITEMS)
        left = page.locator("ul.items > li .kebab").count()
        assert left > 1
        while left:
            page.locator("ul.items > li .kebab").first.focus()
            page.keyboard.press("Enter")
            page.locator(".ctxmenu.scan-menu button", has_text="Remove").click()
            page.locator(".ctxmenu.scan-menu").wait_for(state="detached")
            left -= 1
            assert page.locator("ul.items > li .kebab").count() == left
            where = "ul.items > li .kebab" if left else "#save-btn"
            assert page.evaluate("sel => document.activeElement === document.querySelector(sel)", where), left
        page.context.close()
    finally:
        s.stop()


def test_focus_comes_back_to_a_saved_scan_after_its_new_name(chromium, tmp_path: Path) -> None:
    s = Server(tmp_path)
    s.start()
    try:
        page = _tab(chromium, s.base, s.sign_in(), 1280)
        open_page(page, f"{s.base}/scan", idle=False)
        page.wait_for_function("() => window.__scan && window.__scan.showTab")
        page.evaluate(ITEMS)
        page.evaluate(
            """async () => { for (const name of ['Box one', 'Box two'])
            await window.__scan.api('/scan/api/sessions', 'POST', {name, items: window.__scan.state.items});
            window.__scan.showTab('sessions'); }"""
        )
        row = page.locator("li[data-id]").last
        row.locator(".kebab").focus()
        page.keyboard.press("Enter")
        page.locator(".ctxmenu.scan-menu button", has_text="Rename").click()
        page.locator("#rename-input").fill("New name")
        page.locator(".mtgbox .primary").click()
        page.locator(".mtgbox").wait_for(state="detached")
        page.locator("li[data-id] strong", has_text="New name").wait_for()
        poll(
            page,
            lambda: page.evaluate(
                "() => { const r = document.activeElement.closest('li[data-id]');"
                " return !!r && r.textContent.includes('New name')"
                " && document.activeElement.matches('.kebab'); }"
            ),
        )
        page.context.close()
    finally:
        s.stop()


@pytest.mark.parametrize("name", [MEMBER, LONG_MEMBER])
def test_a_long_app_name_stays_inside_its_row(chromium, server, name: str) -> None:  # noqa: F811
    sid, _ = _seed(server)
    _connect(server, name)
    page = _tab(chromium, server.base, sid, 320)
    for width in (320, 390, 800, 1280):
        for large in (False, True):
            resize(page, {"width": width, "height": 860})
            open_page(page, f"{server.base}/account/assistants")
            if large:
                _large(page)
            got = page.evaluate(
                """name => [...document.querySelectorAll('.yrow.app .nm')]
                .filter(e => e.textContent.includes(name))
                .map(e => { const r = document.createRange(); r.selectNodeContents(e);
                  return r.getBoundingClientRect().right <= e.getBoundingClientRect().right + 0.5; })""",
                name,
            )
            assert got and all(got), (width, large, got)
    page.context.close()


@pytest.mark.parametrize("name", [MEMBER, LONG_MEMBER])
def test_a_long_app_name_stays_inside_the_notice_on_home(chromium, server, name: str) -> None:  # noqa: F811
    sid, _ = _seed(server)
    _connect(server, name)
    page = _tab(chromium, server.base, sid, 320)
    for width in (320, 390, 800, 1280):
        for large in (False, True):
            resize(page, {"width": width, "height": 860})
            open_page(page, f"{server.base}/")
            if large:
                _large(page)
            got = page.evaluate(
                """() => { const n = document.querySelector('.justin').getBoundingClientRect();
                return [...document.querySelectorAll('.justin .t, .justin .t b, .justin .btn')].map(e => {
                  const r = document.createRange(); r.selectNodeContents(e);
                  const t = r.getBoundingClientRect();
                  return [e.textContent.trim(), t.left >= n.left && t.right <= n.right]; }); }"""
            )
            assert len(got) == 3 and all(ok for _, ok in got), (width, large, got)
            assert name in got[2][0]
    page.context.close()


SPARKS = """() => [...document.querySelectorAll('.adm .ui-widgets > .wdg')].map(w => {
  const box = w.getBoundingClientRect(), y = e => e.getBoundingClientRect().bottom;
  const last = Math.max(...[...w.querySelectorAll('.go .btn')].map(y));
  const none = /^0(?![0-9])/.test(w.querySelector('.big').textContent.trim());
  return {top: Math.round(box.top), chart: y(w.querySelector('.spark')), left: Math.round(box.left),
    spare: none && last < 0 ? 0 : box.bottom - last,
    over: document.documentElement.scrollWidth - innerWidth}; })"""


@pytest.mark.parametrize("size", [14, 17, 21, 28])
def test_the_small_charts_in_one_row_stand_on_one_line(chromium, server, size: int) -> None:  # noqa: F811
    sid, _ = _seed(server)
    page = _tab(chromium, server.base, sid, 390)
    bad = {}
    for width in (
        320,
        360,
        390,
        412,
        480,
        580,
        620,
        700,
        800,
        850,
        870,
        900,
        940,
        1000,
        1100,
        1200,
        1280,
        1600,
    ):
        resize(page, {"width": width, "height": 860})
        open_page(page, f"{server.base}/admin/metrics")
        if width < 600:
            page.locator(".glance-lbl").click()
        page.evaluate(
            sized(f"() => document.documentElement.style.setProperty('font-size', '{size}px', 'important')")
        )
        redrawn(page)
        rows: dict[int, list[dict]] = {}
        got = page.evaluate(SPARKS)
        assert len(got) == 4, (width, got)
        for tile in got:
            rows.setdefault(tile["top"], []).append(tile)
        for row in rows.values():
            charts = [t["chart"] for t in row]
            if (
                max(charts) - min(charts) > 1
                or min(t["spare"] for t in row) > 1.5 * size
                or got[0]["over"] > 0
            ):
                bad[width] = row
    assert not bad, bad
    page.context.close()


def test_the_90_day_charts_stay_inside_their_tiles(chromium, server) -> None:  # noqa: F811
    sid, _ = _seed(server)
    page = _tab(chromium, server.base, sid, 390)
    for size in (14, 20, 28):
        for width in (320, 390, 560, 640, 904, 1100, 1160, 1600):
            resize(page, {"width": width, "height": 860})
            open_page(page, f"{server.base}/admin/metrics?days=90")
            if width < 600:
                page.locator(".glance-lbl").click()
            page.evaluate(
                sized(
                    f"() => document.documentElement.style.setProperty('font-size', '{size}px', 'important')"
                )
            )
            redrawn(page)
            got = page.evaluate(
                """() => [...document.querySelectorAll('.adm .wdg .spark')].map(s => [s.children.length,
                  s.lastElementChild.getBoundingClientRect().right -
                  s.closest('.wdg').getBoundingClientRect().right,
                  s.lastElementChild.getBoundingClientRect().width])"""
            )
            over = page.evaluate("() => document.documentElement.scrollWidth - innerWidth")
            assert len(got) == 4 and all(n == 90 and past < 0 and w > 0.7 for n, past, w in got), (
                size,
                width,
                got,
            )
            assert over <= 0, (size, width, over)
    page.context.close()


@pytest.mark.parametrize("name", ["Claude Desktop", "GitHub Copilot"])
def test_a_common_app_name_takes_one_line_in_activity(chromium, server, name: str) -> None:  # noqa: F811
    sid, _ = _seed(server)
    server.db.upsert_user(
        "user-1", email="a@example.test", name=None, preferred_username="alice", groups=["mtg-admins"]
    )
    _connect(server, name)
    server.db.audit("card_added", sub="user-1", client_id="long-app", detail={"count": 3})
    page = _tab(chromium, server.base, sid, 1280)
    for width in (900, 1100, 1280, 1440):
        resize(page, {"width": width, "height": 860})
        open_page(page, f"{server.base}/admin/activity")
        lines = page.evaluate(
            """name => [...document.querySelectorAll('.act-table .ui-app .nm')]
            .filter(e => e.textContent === name).map(e => {
              const r = document.createRange(); r.selectNodeContents(e);
              return r.getClientRects().length; })""",
            name,
        )
        assert lines and set(lines) == {1}, (width, lines)
    page.context.close()
