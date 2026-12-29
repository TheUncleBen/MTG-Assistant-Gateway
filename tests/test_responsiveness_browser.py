from __future__ import annotations

import re
import time
from functools import partial
from pathlib import Path

import httpx
import pytest

from mtg_gateway.archidekt_csv import parse_export, to_deck_json

from . import fake_archidekt as FA
from .test_editor_browser import PNG
from .test_overflow_sweep_browser import CARDS, _seed
from .test_scan_browser import _chromium_path
from .test_suggest_browser import Server
from .test_ui_pass_c_browser import _seed as _parity_seed
from .waits import expect, frame, open_page, quiet, settled

pytest.importorskip("playwright")

THROTTLE = 4
MENU_MS = 100
BOX_MS = 150
CHIP_MS = 150
LONG_TASK_MS = 300
SERVER_MS = 80
HOLD_MS = 450
RUNS = 5
MAX_LOAD = 3.0
CALIBRATION_MS = 22.0
PY_CALIBRATION_MS = 9.0
CALIBRATION = r"""
() => {
  let best = Infinity;
  for (let run = 0; run < 3; run++) {
    const t0 = performance.now();
    const box = document.createElement('div');
    for (let i = 0; i < 6000; i++) {
      const p = document.createElement('p');
      p.textContent = 'calibration line ' + i + ' of the runner load';
      box.appendChild(p);
    }
    let sum = box.textContent.length;
    for (let i = 0; i < 800000; i++) sum += Math.sqrt(i);
    best = Math.min(best, performance.now() - t0 + (sum < 0 ? 1 : 0));
  }
  return best;
}
"""


def load_factor(ms: float, idle_ms: float) -> float:
    return min(MAX_LOAD, max(1.0, ms / idle_ms))


def py_calibration() -> float:
    best = 10.0**6
    for _ in range(3):
        t0 = time.perf_counter()
        sum(i * i for i in range(200_000))
        best = min(best, (time.perf_counter() - t0) * 1000)
    return best


def best_within(budget: int, once, *, least: int = 1, most: int = RUNS, load=None, fixed: int = 0) -> int:
    best = 10**6
    for i in range(most):
        if i >= least and best <= budget:
            break
        best = min(best, once())
    if load is not None and best > budget:
        return round((best - fixed) / load()) + fixed
    return best


MAIN_PAGES = (
    "/",
    "/decks",
    "/decks/42",
    "/decks/42?view=grid",
    "/collection",
    "/search",
    "/cards?q=sol",
    "/history",
    "/history/reports/r1",
    "/reports",
    "/proposals",
    "/watchlist",
    "/account",
    "/admin",
    "/admin/users",
    "/admin/activity",
    "/forum",
    "/forum/Archidekt/General",
    "/forum/thread/700002",
)
HEAVY_PAGES = (
    "/decks/42",
    "/decks/42?view=grid",
    "/collection",
    "/cards?q=sol",
    "/admin",
    "/history/reports/r1",
    "/forum/thread/700002",
    "/account",
)

INIT = r"""
(() => {
  const P = window.__perf = { longtasks: [], start: null, mut: null, paint: null, armed: false };
  try {
    new PerformanceObserver(l => l.getEntries().forEach(e => P.longtasks.push(Math.round(e.duration))))
      .observe({ type: 'longtask', buffered: true });
  } catch (e) {}
  window.__arm = () => { P.start = null; P.mut = null; P.paint = null; P.armed = true; };
  const first = () => { if (P.armed && P.start === null) P.start = performance.now(); };
  ['pointerdown', 'mousedown', 'touchstart', 'keydown', 'contextmenu', 'click', 'input', 'change']
    .forEach(t => document.addEventListener(t, first, true));
  const mo = new MutationObserver(() => {
    if (!P.armed || P.start === null || P.mut !== null) return;
    P.mut = performance.now();
    requestAnimationFrame(() => {
      P.paint = performance.now();
      console.log('__perf:' + Math.round(P.paint - P.start));
    });
  });
  const start = () => mo.observe(document.documentElement,
    { childList: true, subtree: true, attributes: true, characterData: true });
  if (document.documentElement) start(); else document.addEventListener('DOMContentLoaded', start);
})();
"""


@pytest.fixture
def server(tmp_path: Path):
    s = Server(tmp_path, watchlists_enabled=True, writes_enabled=True)
    for cid, name in ((9801, CARDS[-2]), (9802, CARDS[-1])):
        FA.CARD_DB.setdefault(name.lower(), {"id": cid, "oracleCard": {"name": name}})
    cards = parse_export((Path(__file__).parent / "fixtures" / "sample_deck.csv").read_text(encoding="utf-8"))
    s.ark.decks[44] = to_deck_json(cards, deck_id=44, name="Second deck", owner="alice")
    s.ark.users["alice"]["decks"].append(44)
    s.ark.folders.setdefault("alice", []).append({"id": 501, "name": "Brews", "private": False})
    s.ark.add_side_row(42, "Sol Ring")
    _parity_seed(s.ark)
    s.db.upsert_user("user-2", email="bob@example.test", name="Bob", preferred_username="bob", groups=[])
    s.start()
    try:
        yield s
    finally:
        s.stop()


def _exe() -> str:
    exe = _chromium_path()
    assert exe != "missing", "a Chromium build for Playwright is part of this check"
    return exe


class Driver:
    def __init__(self, p, server: Server, sid: str, width: int, exe: str):
        self.server = server
        self.width = width
        self.browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        kw = {"has_touch": True, "is_mobile": True} if width < 600 else {}
        size = {"width": width, "height": 800 if width < 600 else 900}
        self.ctx = self.browser.new_context(viewport=size, service_workers="block", **kw)
        self.ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        self.ctx.route(
            re.compile(r"https://cards\.scryfall\.io/.*"),
            lambda route: route.fulfill(status=200, content_type="image/png", body=PNG),
        )
        self.ctx.add_init_script(INIT)
        self.page = self.ctx.new_page()
        self.cdp = self.ctx.new_cdp_session(self.page)
        self.cdp.send("Emulation.setCPUThrottlingRate", {"rate": THROTTLE})
        self.errors: list[str] = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.perf: list[int] = []
        self.page.on("console", self._console)

    def _console(self, message) -> None:
        if message.text.startswith("__perf:"):
            self.perf.append(int(message.text[7:]))

    def goto(self, path: str) -> None:
        open_page(self.page, self.server.base + path, idle=False)
        frame(self.page)

    def load(self) -> float:
        return load_factor(self.page.evaluate(CALIBRATION), CALIBRATION_MS)

    def measure(
        self, do, *, tries: int = 2, reset=None, budget: int | None = None, fixed: int = 0, load=None
    ) -> int:
        first = [True]

        def once() -> int:
            if not first[0] and reset:
                reset()
                quiet(self.page)
            first[0] = False
            self.perf.clear()
            self.page.evaluate("() => window.__arm()")
            do()
            for _ in range(60):
                if self.perf:
                    break
                self.page.wait_for_timeout(50)
            assert self.perf, "nothing on the page changed after the input"
            return self.perf[0]

        if budget is None:
            return best_within(0, once, least=tries, most=tries)
        if reset is None:
            return best_within(budget, once, least=tries, most=tries, load=load or self.load, fixed=fixed)
        return best_within(budget, once, least=tries, load=load or self.load, fixed=fixed)

    def close(self) -> None:
        self.browser.close()

    def held(self, pattern):
        return _Held(self.page, pattern)

    def menu(self):
        return self.page.locator(".ctxmenu").first

    def box(self):
        return self.page.locator(".mtgbox-scrim .mtgbox").first

    def escape(self) -> None:
        self.page.keyboard.press("Escape")

    def hold(self, locator) -> None:
        b = locator.bounding_box()
        assert b is not None
        x, y = b["x"] + b["width"] / 2, b["y"] + min(b["height"] / 2, 30)
        self.cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
        self.page.locator(".ctxmenu").first.wait_for(timeout=5000)
        self.cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})


class _Held:
    def __init__(self, page, pattern):
        self.page, self.pattern, self.routes = page, pattern, []

    def __enter__(self):
        self.page.route(self.pattern, lambda route: self.routes.append(route))
        return self

    def __exit__(self, *exc):
        return False

    def reached(self) -> None:
        for _ in range(100):
            if self.routes:
                break
            self.page.wait_for_timeout(50)
        assert self.routes, "the input sent no request"

    def release(self) -> None:
        self.reached()
        self.routes[0].continue_()
        self.page.unroute(self.pattern)
        self.page.wait_for_url(self.pattern)
        self.page.wait_for_load_state("load")


def _drivers(p, server: Server, sid: str, exe: str):
    for width in (390, 1366):
        d = Driver(p, server, sid, width, exe)
        try:
            yield d
        finally:
            d.close()


def test_menus_open_within_one_beat(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    sid, _pending = _seed(server)
    exe = _exe()
    slow: list[tuple] = []
    with sync_playwright() as p:
        for d in _drivers(p, server, sid, exe):
            page = d.page
            d.goto("/decks")
            tile = page.locator("li.deck[data-deck-id]").first
            kebab = tile.locator("button.kebab").first
            ms = d.measure(partial(kebab.click, no_wait_after=True), reset=d.escape, budget=MENU_MS)
            assert d.menu().is_visible()
            slow.append(("decks ⋮", d.width, ms))
            d.escape()
            quiet(page)
            right = partial(tile.click, button="right", position={"x": 20, "y": 20}, no_wait_after=True)
            ms = d.measure(right, reset=d.escape, budget=MENU_MS)
            assert d.menu().is_visible()
            slow.append(("decks right-click", d.width, ms))
            d.escape()
            if d.width < 600:
                d.goto("/decks")
                tile = page.locator("li.deck[data-deck-id]").first

                def fresh(d: Driver = d) -> None:
                    d.escape()
                    d.goto("/decks")

                ms = d.measure(partial(d.hold, tile), reset=fresh, budget=MENU_MS + HOLD_MS, fixed=HOLD_MS)
                assert d.menu().is_visible()
                slow.append(("decks hold", d.width, ms - HOLD_MS))
                d.escape()
            d.goto("/decks/42")
            card = page.locator(".deckview li[data-card]").first
            right = partial(card.click, button="right", position={"x": 10, "y": 10}, no_wait_after=True)
            ms = d.measure(right, reset=d.escape, budget=MENU_MS)
            assert d.menu().is_visible()
            slow.append(("deck card right-click", d.width, ms))
            d.escape()
            d.goto("/decks/42?view=text")
            custom = page.locator(".deckview .row[data-custom-id='41']")
            custom.scroll_into_view_if_needed()
            right = partial(custom.click, button="right", position={"x": 10, "y": 10}, no_wait_after=True)
            ms = d.measure(right, reset=d.escape, budget=MENU_MS)
            assert d.menu().is_visible()
            slow.append(("custom card right-click", d.width, ms))
            d.escape()
            d.goto("/forum/thread/700002")
            reply_kebab = page.locator("#comments .kebab").first
            reply_kebab.scroll_into_view_if_needed()
            ms = d.measure(partial(reply_kebab.click, no_wait_after=True), reset=d.escape, budget=MENU_MS)
            assert d.menu().is_visible()
            slow.append(("forum reply ⋮", d.width, ms))
            d.escape()
            d.goto("/admin/users")
            row_kebab = page.locator(".adm .ui-table .act .kebab").first
            ms = d.measure(partial(row_kebab.click, no_wait_after=True), reset=d.escape, budget=MENU_MS)
            assert d.menu().is_visible()
            slow.append(("admin users ⋮", d.width, ms))
            assert d.errors == [], d.errors
    print("menus (ms at 4x):", slow)
    over = [s for s in slow if s[2] > MENU_MS]
    assert not over, f"menus over {MENU_MS} ms at 4x: {over}; all: {slow}"


def _box_from_menu(d: Driver, item: str) -> int:
    tile = d.page.locator("li.deck[data-deck-id]").first
    tile.locator("button.kebab").first.click(no_wait_after=True)
    d.menu().wait_for()
    entry = d.menu().locator("[role=menuitem]", has_text=item).first
    ms = d.measure(partial(entry.click, no_wait_after=True), tries=1)
    assert d.box().is_visible(), item
    d.escape()
    quiet(d.page)
    return ms


def _longest_task(d: Driver, path: str) -> int:
    open_page(d.page, d.server.base + path, idle=False)
    d.page.wait_for_timeout(700)
    tasks = d.page.evaluate("() => window.__perf.longtasks")
    return max(tasks or [0])


def test_boxes_open_within_one_beat(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    sid, _pending = _seed(server)
    exe = _exe()
    slow: list[tuple] = []
    with sync_playwright() as p:
        for d in _drivers(p, server, sid, exe):
            page = d.page
            d.goto("/decks")
            opener = page.locator("[data-box-open=newdeck]").first
            ms = d.measure(partial(opener.click, no_wait_after=True), reset=d.escape, budget=BOX_MS)
            assert d.box().is_visible() and "New deck" in d.box().inner_text()
            slow.append(("New deck", d.width, ms))
            d.escape()
            quiet(page)
            new_folder = page.locator("[data-new-folder]").first
            ms = d.measure(partial(new_folder.click, no_wait_after=True), reset=d.escape, budget=BOX_MS)
            assert d.box().is_visible()
            slow.append(("New folder", d.width, ms))
            d.escape()
            quiet(page)
            for item in ("Export", "Delete"):
                slow.append(
                    (
                        f"menu {item}",
                        d.width,
                        best_within(BOX_MS, partial(_box_from_menu, d, item), load=d.load),
                    )
                )
            d.goto("/admin/users")
            bob = page.locator(".au .ui-table .tr.mem").filter(has_text="bob@example.test")
            bob.locator(".kebab").first.click(no_wait_after=True)
            d.menu().wait_for()
            before = d.load()
            with d.held(re.compile(r"/admin/users\?")) as held:
                disable = d.menu().locator("[role=menuitem]", has_text="Disable…").first
                ms = d.measure(
                    partial(disable.click, no_wait_after=True),
                    tries=1,
                    budget=BOX_MS,
                    load=partial(float, before),
                )
                slow.append(("admin Disable… (navigation bar)", d.width, ms))
            held.release()
            assert d.box().is_visible() and "Disable" in d.box().inner_text()
            d.escape()
            d.goto("/account/details")
            acct = page.locator("main [data-box-open]").first
            if acct.count():
                ms = d.measure(partial(acct.click, no_wait_after=True), reset=d.escape, budget=BOX_MS)
                assert d.box().is_visible()
                slow.append(("account box", d.width, ms))
                d.escape()
            assert d.errors == [], d.errors
    print("boxes (ms at 4x):", slow)
    over = [s for s in slow if s[2] > BOX_MS]
    assert not over, f"boxes over {BOX_MS} ms at 4x: {over}; all: {slow}"


def test_chips_filters_sizes_and_searches_respond_at_once(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    sid, _pending = _seed(server)
    exe = _exe()
    slow: list[tuple] = []
    with sync_playwright() as p:
        for d in _drivers(p, server, sid, exe):
            page = d.page
            d.goto("/decks/42?view=grid")
            sizes = page.locator("[data-card-size-set]")
            current = page.evaluate("() => document.documentElement.getAttribute('data-card-size')")
            other = sizes.filter(has_not=page.locator(f"[data-card-size-set='{current}']")).first
            if d.width < 600 and not other.is_visible():
                page.locator(".toolbar .viewbtn").click()
                page.locator(".mtgbox[role=dialog]:not([hidden]) .viewsheet .sizeseg").wait_for(timeout=3000)
                other = page.locator(".viewsheet .sizeseg button[aria-pressed=false]").first
                back = page.locator(".viewsheet .sizeseg button", has_text=current.upper()).first
            else:
                back = page.locator(f"[data-card-size-set='{current}']").first
            undo = partial(back.click, no_wait_after=True)
            ms = d.measure(partial(other.click, no_wait_after=True), reset=undo, budget=CHIP_MS)
            slow.append(("card size", d.width, ms))
            d.goto("/decks")
            q = page.locator("#listform #q")
            q.click()
            settled(page)
            frame(page)
            ms = d.measure(partial(page.keyboard.type, "s"), tries=1, budget=CHIP_MS)
            assert page.locator("#decks-list[aria-busy=true]").count() == 1
            slow.append(("decks search letter", d.width, ms))
            expect(page.locator("#decks-list[aria-busy=true]")).to_have_count(0)
            d.goto("/cards?q=sol")
            cq = page.locator("#cs-form input[name=q]").first
            if not cq.is_visible():
                page.locator(".sp-open").first.click()
                expect(cq).to_be_visible()
            cq.click()
            settled(page)
            frame(page)
            ms = d.measure(partial(page.keyboard.type, "a"), tries=1, budget=CHIP_MS)
            assert page.locator(".cs-results[aria-busy=true]").count() == 1
            slow.append(("card search letter", d.width, ms))
            expect(page.locator(".cs-results[aria-busy=true]")).to_have_count(0)
            d.goto("/proposals")
            before = d.load()
            with d.held(re.compile(r"/proposals\?show=")) as held:
                chip = page.locator(".ui-chips a:not([aria-current])").first
                ms = d.measure(
                    partial(chip.click, no_wait_after=True),
                    tries=1,
                    budget=CHIP_MS,
                    load=partial(float, before),
                )
                slow.append(("proposals chip (navigation bar)", d.width, ms))
            held.release()
            d.goto("/collection?view=list")
            sort_btn = page.locator("#col-sort + button.msel-btn").first
            if sort_btn.is_visible():
                ms = d.measure(partial(sort_btn.click, no_wait_after=True), tries=1, budget=CHIP_MS)
                assert sort_btn.get_attribute("aria-expanded") == "true"
                slow.append(("collection sort list", d.width, ms))
                d.escape()
            assert d.errors == [], d.errors
    print("controls (ms at 4x):", slow)
    over = [s for s in slow if s[2] > CHIP_MS]
    assert not over, f"controls over {CHIP_MS} ms at 4x: {over}; all: {slow}"


def test_no_long_task_over_budget_while_the_heaviest_pages_load(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    sid, _pending = _seed(server)
    exe = _exe()
    worst: list[tuple] = []
    with sync_playwright() as p:
        for d in _drivers(p, server, sid, exe):
            for path in HEAVY_PAGES:
                worst.append(
                    (
                        path,
                        d.width,
                        best_within(LONG_TASK_MS, partial(_longest_task, d, path), least=2, load=d.load),
                    )
                )
            assert d.errors == [], d.errors
    print("longest task on load (ms at 4x):", worst)
    over = [w for w in worst if w[2] > LONG_TASK_MS]
    assert not over, f"long tasks over {LONG_TASK_MS} ms at 4x: {over}; all: {worst}"


ROW_BATCHES = r"""
(() => {
  const B = window.__rows = [];
  let frame = 0;
  const tick = () => { frame += 1; requestAnimationFrame(tick); };
  requestAnimationFrame(tick);
  new MutationObserver(records => {
    let n = 0;
    records.forEach(r => r.addedNodes.forEach(x => {
      if (x.nodeType === 1 && x.matches('li.erow') && x.closest('.existing')) n += 1;
    }));
    if (n) B.push([frame, n]);
  }).observe(document, { childList: true, subtree: true });
})();
"""


def test_the_server_answers_main_pages_fast_and_static_files_are_kept(server: Server) -> None:
    sid, pending = _seed(server)
    h = httpx.Client(base_url=server.base, cookies={"mtg_session": sid}, timeout=30)
    slow: list[tuple] = []
    for path in MAIN_PAGES + (f"/proposals/{pending}",):
        h.get(path)
        best = 10**6
        for _ in range(3):
            r = h.get(path)
            assert r.status_code == 200, (path, r.status_code)
            m = re.search(r"total;dur=([\d.]+)", r.headers.get("server-timing", ""))
            assert m, (path, r.headers.get("server-timing"))
            best = min(best, float(m.group(1)))
        if best > SERVER_MS:
            best = round(best / load_factor(py_calibration(), PY_CALIBRATION_MS), 1)
        slow.append((path, best))
        kept = "no-store" if path.startswith(("/account", "/admin")) else "private, no-cache"
        assert r.headers["cache-control"] == kept, path
    print("server time (ms):", slow)
    over = [s for s in slow if s[1] > SERVER_MS]
    assert not over, f"server time over {SERVER_MS} ms: {over}; all: {slow}"
    page = h.get("/decks/42").text
    refs = sorted(set(re.findall(r"(?:src|href)='(/static/[^']+\?v=[0-9a-f]+)'", page)))
    assert len(refs) >= 8, refs
    for ref in refs:
        r = h.get(ref)
        assert r.status_code == 200, ref
        assert r.headers["cache-control"] == "public, max-age=31536000, immutable", (ref, r.headers)
        assert r.headers.get("etag"), ref
        again = h.get(ref, headers={"If-None-Match": r.headers["etag"]})
        assert again.status_code == 304, ref
    tags = re.findall(r"<script src='/static/[^>]*>", page)
    early = [tag for tag in tags if " async" in tag]
    assert len(tags) >= 8 and all(" defer" in tag for tag in tags if tag not in early), tags
    assert len(early) == 1 and "/static/still.js" in early[0], early


WATCH = r"""
() => {
  const W = window.__looks = [];
  const look = n => n.nodeType === 1 && (
    n.getAttribute('aria-busy') === 'true' || n.classList.contains('loading') ||
    (n.querySelector && n.querySelector("[aria-busy='true'], .loading")));
  new MutationObserver(list => list.forEach(m => {
    if (m.type === 'attributes' && look(m.target)) W.push(m.target.outerHTML.slice(0, 120));
    m.addedNodes.forEach(n => { if (look(n)) W.push(n.outerHTML.slice(0, 120)); });
  })).observe(document.documentElement,
    { subtree: true, childList: true, attributes: true, attributeFilter: ['aria-busy', 'class'] });
}
"""


def test_loading_looks_only_where_the_page_waits_on_the_gateway(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    sid, _pending = _seed(server)
    exe = _exe()
    with sync_playwright() as p:
        for d in _drivers(p, server, sid, exe):
            _loading_looks(d)
            assert d.errors == [], d.errors


def _loading_looks(d: Driver) -> None:
    page = d.page
    asked: list[str] = []

    def record(req) -> None:
        if req.url.startswith(d.server.base) and "/static/" not in req.url and req.resource_type != "image":
            asked.append(req.method + " " + req.url[len(d.server.base) :])

    page.on("request", record)

    def local(name: str, do, undo=None, remembers: bool = False, reads: str = "") -> None:
        asked.clear()
        page.evaluate(WATCH)
        do()
        page.wait_for_timeout(400)
        looks = page.evaluate("() => window.__looks")
        waits = [
            a
            for a in asked
            if not (remembers and a == "POST /api/v1/prefs") and a not in ("GET /notifications/count", reads)
        ]
        assert waits == [] and looks == [], (name, d.width, asked, looks)
        if undo:
            undo()
            quiet(page)

    d.goto("/decks")
    tile = page.locator("li.deck[data-deck-id]").first
    local("deck ⋮ menu", tile.locator("button.kebab").first.click, d.escape)
    local(
        "New deck box",
        page.locator("[data-box-open=newdeck]").first.click,
        d.escape,
        reads="GET /decks/api/folders",
    )
    d.goto("/decks/42?view=text")
    card = page.locator(".deckview li[data-card]").first
    local("deck card menu", partial(card.click, button="right", position={"x": 10, "y": 10}), d.escape)
    d.goto("/decks/42?view=grid")
    current = page.evaluate("() => document.documentElement.getAttribute('data-card-size')")
    other = page.locator(f"[data-card-size-set]:visible:not([data-card-size-set='{current}'])").first
    if other.count():
        back = page.locator(f"[data-card-size-set='{current}']").first
        local("card size", other.click, back.click, remembers=True)
    d.goto("/collection?view=list")
    sort_btn = page.locator("#col-sort + button.msel-btn").first
    if sort_btn.is_visible():
        local("collection sort list", sort_btn.click, d.escape)
    d.goto("/decks/42/settings")
    reset = page.locator("#categories button[type=reset]")
    if reset.count() and reset.first.is_visible():
        local("categories Undo changes", reset.first.click)
    d.goto("/decks")
    with d.held(re.compile(r"/delete-info")) as held:
        page.evaluate(WATCH)
        tile = page.locator("li.deck[data-deck-id]").first
        tile.locator("button.kebab").first.click()
        d.menu().wait_for()
        d.menu().locator("[role=menuitem]", has_text="Delete").first.click()
        d.box().wait_for()
        held.reached()
        expect(d.box().locator(".loading")).to_have_count(1)
        assert held.routes, "Delete… read nothing from the gateway"
        assert d.box().locator(".loading").count() == 1
        assert page.evaluate("() => window.__looks"), "no loading look while it waited"
        held.routes[0].continue_()
        page.unroute(held.pattern)
    d.escape()


def test_category_boxes_and_the_companion_switch_respond_at_once(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    from .test_deck_categories import _give_categories

    _give_categories(server.ark)
    server.ark.decks[42]["categories"].append({"name": "Spare", "isPremier": False, "includedInDeck": True})
    sid, _pending = _seed(server)
    exe = _exe()
    slow: list[tuple] = []
    with sync_playwright() as p:
        for d in _drivers(p, server, sid, exe):
            page = d.page
            d.goto("/decks/42/settings")
            for what, button in (
                ("category Delete", "#categories li[data-name='Ramp'] button.del"),
                ("Delete unused", "#categories button[value=unused]"),
            ):
                opener = page.locator(button).first
                opener.scroll_into_view_if_needed()
                ms = d.measure(partial(opener.click, no_wait_after=True), reset=d.escape, budget=BOX_MS)
                assert d.box().is_visible(), what
                slow.append((what, d.width, ms, BOX_MS))
                d.escape()
                quiet(page)
            d.goto("/decks/42")
            card = page.locator(".deckview li[data-card]").first

            def press(card=card, d=d, page=page) -> int:
                was = card.get_attribute("data-companion")
                card.click(button="right", position={"x": 10, "y": 10}, no_wait_after=True)
                d.menu().wait_for()
                if d.menu().locator("button.ghead.fold").count():
                    d.menu().locator("button.ghead.fold").click()
                item = d.menu().locator("[role=menuitemcheckbox]", has_text="Companion").first
                ms = d.measure(partial(item.click, no_wait_after=True), tries=1)
                assert card.get_attribute("data-companion") == (None if was else "1"), was
                expect(page.locator(".histtools button", has_text="Undo")).to_be_enabled()
                return ms

            slow.append(
                ("Companion switch", d.width, best_within(CHIP_MS, press, least=2, load=d.load), CHIP_MS)
            )
            assert d.errors == [], d.errors
    print("0.7.42 controls (ms at 4x):", slow)
    over = [s for s in slow if s[2] > s[3]]
    assert not over, f"over budget at 4x: {over}; all: {slow}"


RELAYOUT_MS = 25
RELAYOUT_SHARE = 0.75
RELAYOUT_WIDE = 1000


def relayout_over(width: int, row_ms: float, all_ms: float, load: float) -> list[str]:
    over = []
    if row_ms > RELAYOUT_MS and row_ms / min(MAX_LOAD, max(1.0, load)) > RELAYOUT_MS:
        over.append(f"{row_ms:.0f} ms over {RELAYOUT_MS} at load {load:.2f}")
    if width >= RELAYOUT_WIDE and row_ms > all_ms * RELAYOUT_SHARE:
        over.append(f"{row_ms:.0f} ms over {RELAYOUT_SHARE} of the unclipped {all_ms:.0f} ms")
    return over


def test_a_change_in_one_deck_row_relays_out_its_stack_alone(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    sid, _pending = _seed(server)
    exe = _exe()
    slow: list[tuple] = []
    over: list[tuple] = []
    with sync_playwright() as p:
        for d in _drivers(p, server, sid, exe):
            d.goto("/decks/42?view=text")
            assert d.page.locator(".deckview.text li.row").count() > 30
            row_ms, all_ms = d.page.evaluate(
                """() => {
                  const rows = [...document.querySelectorAll('.deckview.text li.row')];
                  const before = document.createElement('style');
                  before.textContent = '.deckview.text .stack{overflow:visible!important}';
                  function change(r) {
                    const mark = document.createElement('span');
                    mark.className = 'mc';
                    mark.textContent = 'Companion';
                    document.body.offsetHeight;
                    const t0 = performance.now();
                    r.appendChild(mark);
                    document.body.offsetHeight;
                    const ms = performance.now() - t0;
                    mark.remove();
                    document.body.offsetHeight;
                    return ms;
                  }
                  let row = Infinity, all = Infinity;
                  for (let i = 0; i < 5; i++) {
                    const r = rows[(i * 7) % rows.length];
                    row = Math.min(row, change(r));
                    document.head.appendChild(before);
                    all = Math.min(all, change(r));
                    before.remove();
                  }
                  document.body.offsetHeight;
                  return [row, all];
                }"""
            )
            load = d.load() if row_ms > RELAYOUT_MS else 1.0
            slow.append(
                ("row relayout", d.width, round(row_ms), "unclipped", round(all_ms), "load", round(load, 2))
            )
            for problem in relayout_over(d.width, row_ms, all_ms, load):
                over.append((d.width, problem))
            assert d.errors == [], d.errors
    print("row relayout (ms at 4x):", slow)
    assert not over, f"over budget at 4x: {over}; all: {slow}"
