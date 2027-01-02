from __future__ import annotations

import re
import time

import pytest

from .test_cardsearch_browser import _chromium, _page
from .test_overflow_sweep_browser import MEASURE, _seed, server  # noqa: F401
from .test_suggest_browser import Server
from .test_text_zoom_browser import ROOT_200, TEXT_200
from .waits import open_page, page_ready, redrawn

pytest.importorskip("playwright")

SUB = "user-1"
TEN_EM = 160

STRIPS = """() => {
  const vw = document.documentElement.clientWidth;
  const shown = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const inBtn = (n) => !!(n.parentElement && n.parentElement.closest('.btn, button, .nx, progress'));
  const text = (root, pick) => {
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT), rects = [], broken = [];
    for (let n = w.nextNode(); n; n = w.nextNode()) {
      if (!n.textContent.trim() || !pick(n)) continue;
      const re = /\\S+/g; let m;
      while ((m = re.exec(n.textContent))) {
        const q = document.createRange(); q.setStart(n, m.index); q.setEnd(n, m.index + m[0].length);
        const rs = [...q.getClientRects()].filter(r => r.width > 0);
        if (rs.length > 1) broken.push(m[0]);
        rects.push(...rs);
      }
    }
    return {rects, broken};
  };
  const lines = (rects) => {
    const rows = [];
    for (const r of [...rects].sort((a, b) => a.top - b.top)) {
      const row = rows.find(x => Math.abs(x.top - r.top) < r.height / 2 + 1);
      if (row) { row.left = Math.min(row.left, r.left); row.right = Math.max(row.right, r.right);
        row.bottom = Math.max(row.bottom, r.bottom); }
      else rows.push({top: r.top, bottom: r.bottom, left: r.left, right: r.right});
    }
    return rows.map(x => ({top: Math.round(x.top), bottom: Math.round(x.bottom),
      left: Math.round(x.left), right: Math.round(x.right)}));
  };
  const box = (r) => ({left: Math.round(r.left), right: Math.round(r.right), top: Math.round(r.top),
    bottom: Math.round(r.bottom), width: Math.round(r.width), height: Math.round(r.height)});
  return {
    vw, scroll: document.documentElement.scrollWidth - vw,
    strips: [...document.querySelectorAll('.notice')].filter(shown).map(n => {
      const cs = getComputedStyle(n), nb = n.getBoundingClientRect();
      const content = n.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
      const pad = parseFloat(cs.paddingTop);
      const x = n.querySelector(':scope > .nx');
      const nt = n.querySelector(':scope > .nt');
      const xrow = x ? x.getBoundingClientRect().height + 2 * parseFloat(getComputedStyle(x).marginTop) : 0;
      const ns = nt ? getComputedStyle(nt) : null;
      const body = nt ? nt.clientHeight - parseFloat(ns.paddingTop) - parseFloat(ns.paddingBottom) : 0;
      const words = text(n, t => !inBtn(t));
      const btns = [...n.querySelectorAll('.btn, button')].filter(b => !b.classList.contains('nx'))
        .filter(shown).map(b => {
          const t = text(b, () => true);
          const c = b.cloneNode(true);
          c.style.cssText = 'position:absolute;visibility:hidden;white-space:nowrap;' +
            'width:max-content;max-width:none';
          n.appendChild(c);
          const natural = c.getBoundingClientRect().width;
          c.remove();
          return {text: b.textContent.trim(), box: box(b.getBoundingClientRect()),
            lines: lines(t.rects).length, broken: t.broken, natural: Math.round(natural)};
        });
      const bts = [...n.querySelectorAll('.btn, button')].filter(b => !b.classList.contains('nx'))
        .map(b => b.getBoundingClientRect());
      const rows = lines(text(n, t => !inBtn(t) && !t.parentElement.closest('ul')).rects);
      const withBtn = (l) => bts.some(b => b.top < l.bottom && l.top < b.bottom);
      const gaps = [];
      for (let i = 1; i < rows.length; i++)
        if (!withBtn(rows[i]) && !withBtn(rows[i - 1])) gaps.push(rows[i].top - rows[i - 1].top);
      return {cls: n.className, text: n.textContent.trim().replace(/\\s+/g, ' ').slice(0, 60),
        box: box(nb), content: Math.round(content), x: x ? box(x.getBoundingClientRect()) : null,
        nt: nt ? Math.round(nt.clientWidth) : null, gaps, pad, xrow, body,
        lines: lines(words.rects), broken: words.broken, btns,
        links: [...n.querySelectorAll('a:not(.btn)')].filter(shown).map(a => {
          const ab = a.getBoundingClientRect(), own = text(a, () => true).rects;
          const sameLine = (r) => own.some(o => Math.abs(o.top - r.top) < r.height / 2);
          const near = text(n, t => !inBtn(t) && !a.contains(t)).rects.filter(r => !sameLine(r))
            .filter(r => r.left < ab.right && ab.left < r.right && r.top < ab.bottom && ab.top < r.bottom);
          return {text: a.textContent.trim(), box: box(ab), pieces: a.getClientRects().length,
            over: near.map(r => box(r))};
        })};
    })
  };
}"""


def _zoom(page, zoom: str) -> None:
    if zoom != "none":
        page.evaluate(ROOT_200 if zoom == "root" else TEXT_200)
        redrawn(page)


def _column(s: dict) -> int:
    if s["nt"]:
        return s["nt"]
    left = min(ln["left"] for ln in s["lines"])
    reach = max(ln["right"] for ln in s["lines"])
    right = s["box"]["left"] + (s["box"]["width"] - s["content"]) / 2 + s["content"]
    for b in s["btns"]:
        bb = b["box"]
        beside = bb["left"] >= reach - 1
        if beside and any(bb["top"] < ln["bottom"] and ln["top"] < bb["bottom"] for ln in s["lines"]):
            right = min(right, bb["left"])
    return round(right - left)


def _check(where: str, got: dict, *, expect: str, touch: bool) -> None:
    assert got["scroll"] <= 0, (where, got["scroll"])
    strips = [s for s in got["strips"] if expect in s["cls"] or expect in s["text"]]
    assert strips, (where, expect, [s["cls"] for s in got["strips"]])
    for s in strips:
        assert s["box"]["left"] >= -1 and s["box"]["right"] <= got["vw"] + 1, (where, s["box"])
        assert s["lines"], (where, s)
        assert s["broken"] == [], (where, s["broken"], s["text"])
        if len(s["lines"]) > 1:
            assert _column(s) >= TEN_EM, (where, _column(s), s)
        if s["x"]:
            assert s["box"]["width"] - s["nt"] <= 80, (where, s["box"]["width"], s["nt"])
            first = s["lines"][0]
            assert s["x"]["top"] < first["bottom"] and first["top"] < s["x"]["bottom"], (where, s)
            assert s["x"]["right"] <= first["left"] + 1, (where, s)
        for b in s["btns"]:
            assert b["broken"] == [], (where, b, s["text"])
            bb = b["box"]
            assert bb["left"] >= s["box"]["left"] - 1 and bb["right"] <= s["box"]["right"] + 1, (where, b, s)
            assert bb["top"] >= s["box"]["top"] - 1 and bb["bottom"] <= s["box"]["bottom"] + 1, (where, b, s)
            assert bb["height"] >= 44, (where, b)
            if b["lines"] > 1:
                assert b["natural"] > s["content"], (where, b, s)
            assert bb["width"] >= 44, (where, b)
        assert max(s["gaps"], default=0) - min(s["gaps"], default=0) <= 1, (where, s["gaps"], s["text"])
        for a in s["links"]:
            assert a["over"] == [], (where, a)
            if "Show them first" in a["text"]:
                assert a["box"]["height"] >= 44 and a["box"]["width"] >= 44, (where, a)
                least = max(s["body"], s["xrow"])
                assert s["box"]["height"] <= least + 2 * s["pad"] + 1, (where, s)


def _jobs(srv: Server, jid: str, state: str, done: int, result: dict | None = None) -> None:
    jobs = srv.app.state.gateway.collection_jobs
    items = [{"name": f"Card {i}", "quantity": 1} for i in range(130)]
    jobs.store.start(SUB, jid, "import", items, None)
    jobs.store.update(SUB, jid, state=state, done=done, result=result)


@pytest.mark.parametrize("width", [320, 360, 412, 1280])
@pytest.mark.parametrize("zoom", ["none", "root", "text"])
def test_every_notice_keeps_its_x_its_words_and_its_buttons_in_the_strip(
    server: Server,  # noqa: F811
    width: int,
    zoom: str,
) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid, _pending = _seed(server)
    gw = server.app.state.gateway
    touch = width < 900
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, "light", exe)

        def look(path: str, expect: str, *, name: str = "") -> None:
            open_page(page, f"{server.base}{path}")
            _zoom(page, zoom)
            _check(f"{name or path} @{width} {zoom}", page.evaluate(STRIPS), expect=expect, touch=touch)

        server.ark.fail_collection_reads = True
        try:
            look("/collection?q=never-read-before", "held", name="busy")
        finally:
            server.ark.fail_collection_reads = False
        look("/collection?err=writes", "error")
        look("/collection?err=busyimport", "error")
        look("/collection?ok=added", "ok")
        _jobs(
            server,
            "job3",
            "done",
            130,
            {"added": [{"index": 0, "went_to": "existing"}], "skipped": [{"index": 1}, {"index": 2}]},
        )
        look("/collection", "ok", name="import results")
        _jobs(
            server,
            "job1",
            "stopped",
            120,
            {"added": [], "skipped": [], "stopped": "Archidekt is not answering right now"},
        )
        look("/collection?import=job1", "stopped")
        _jobs(server, "job2", "running", 40, None)
        look("/collection?import=job2", "importing")
        gw.collection_jobs.store.update(
            SUB, "job2", state="done", done=130, result={"added": [], "skipped": []}
        )
        page.wait_for_url(re.compile(r"ok=imported|err=nothingimported"))
        page_ready(page, idle=True)
        open_page(page, f"{server.base}/decks/new")
        page.locator("#newdeck #name").fill("Old idea")
        page.keyboard.press("Escape")
        page.wait_for_function("() => document.getElementById('newdeck').hidden")
        look("/decks/new", "draft-note")
        page.locator("#newdeck .draft-note button", has_text="Discard").click()
        import httpx

        h = httpx.Client(base_url=server.base, cookies={"mtg_session": sid}, timeout=30)
        for path in (
            "/collection?view=list&sort=edition&dir=desc",
            "/lists/templates",
            "/users/alice",
            "/search?q=Sample",
        ):
            assert h.get(path).status_code == 200, path
        open_page(page, f"{server.base}/decks/42")
        csrf = page.evaluate("() => document.querySelector('[name=csrf]').value")
        r = h.post(
            "/collection/api/add",
            headers={"X-CSRF-Token": csrf},
            json={"items": [{"name": "Island", "quantity": 1}], "source": "scan"},
        )
        assert r.status_code == 200, r.text
        decks = gw.decks
        decks._page_decks = {k: (v[0] - 7 * 3600, v[1]) for k, v in decks._page_decks.items()}
        gw.collection.first_page_ttl = 0
        decks.client.pacer._open_until = time.monotonic() + 600
        try:
            look("/collection?view=list&sort=edition&dir=desc", "held", name="held binder")
            look("/collection?view=list&sort=edition&dir=desc", "you added", name="added line")
            look("/decks/42", "held")
            assert page.evaluate(MEASURE) == [], ("/decks/42", width, zoom)
            look("/lists/templates", "held")
            look("/users/alice", "held")
            look("/search?q=Sample", "held")
            look("/forum", "held")
        finally:
            decks.client.pacer._open_until = 0
        open_page(page, f"{server.base}/collection?view=list")
        _zoom(page, zoom)
        page.evaluate("() => { window.MtgMenu.toast = null; }")
        row = page.locator("li[data-id]").first
        assert row.locator("form.qty output").inner_text().strip() == "1"
        row.locator("form.qty button[value=dec]").click()
        page.locator("#col-notes .notice[data-strip]", has_text="Removed").wait_for()
        _check(f"Undo @{width} {zoom}", page.evaluate(STRIPS), expect="removed from", touch=touch)
        page.locator("#col-notes .notice[data-strip] button", has_text="Undo").click()
        page.locator("#col-notes .notice[data-strip]", has_text="back in your binder").wait_for()
        page.context.clear_cookies()
        page.locator("li[data-id]", has_text="Bannerkeeper").first.locator(
            "form.qty button[value=inc]"
        ).click()
        page.locator("#col-notes .notice[data-strip]", has_text="signed out").wait_for()
        _check(f"Sign in @{width} {zoom}", page.evaluate(STRIPS), expect="signed out", touch=touch)
        assert errors == []
        browser.close()
