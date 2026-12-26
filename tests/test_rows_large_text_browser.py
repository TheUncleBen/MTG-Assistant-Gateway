from __future__ import annotations

import re
import time
from pathlib import Path

import pytest

from .test_assistant_modes_browser import _app
from .test_cardsearch_browser import PNG
from .test_deck_categories import _give_categories
from .test_menus_browser import _exe, _seed_rows, _server
from .test_text_zoom_browser import TEXT_200
from .waits import open_page, redrawn, sideways

pytest.importorskip("playwright")

APP_UA = "Mozilla/5.0 (Linux; Android 16; wv) Chrome/140 Mobile Safari/537.36 MTGAssistant/0.7.46"
LONG_LIST = "Trades for the Friday commander night and the big spring tournament"
PAGES = {
    "/watchlist": ".w-t .tr[id^='wr-'], .w-t .tr.wgrp",
    "/proposals": ".pr-table .tr:not(.th):not(.group)",
    "/history": ".hy-table .tr:not(.th):not(.daygroup):not(.group)",
    "/reports": ".rp-t .tr:not(.th):not(.group)",
    "/collection/lists": ".lp-hub .yrow",
    "/account/details": ".ygrp .yrow",
    "/account/assistants": ".ygrp .yrow",
    "/decks/42?view=text": ".deckview .stackhead, .deckview li.row",
}
NAMES = ".t, .t a, a.wcard, .lbl, .gname b, .title, .n .name, .nm"
ROWS = r"""
([sel, names]) => {
  const rows = [...document.querySelectorAll(sel)].filter(r => r.getClientRects().length);
  const out = [];
  for (const r of rows) {
    const rb = r.getBoundingClientRect();
    const breaks = [], narrow = [];
    for (const n of r.querySelectorAll(names)) {
      if (!n.getClientRects().length || !n.textContent.trim()) continue;
      const fs = parseFloat(getComputedStyle(n).fontSize);
      const nb = n.getBoundingClientRect();
      const walk = document.createTreeWalker(n, NodeFilter.SHOW_TEXT);
      for (let t = walk.nextNode(); t; t = walk.nextNode()) {
        for (const m of t.textContent.matchAll(/[^\s-]+/g)) {
          const rg = document.createRange();
          rg.setStart(t, m.index); rg.setEnd(t, m.index + m[0].length);
          const rects = [...rg.getClientRects()].filter(q => q.width > 0);
          const lines = new Set(rects.map(q => Math.round(q.top))).size;
          if (lines < 2) continue;
          const width = rects.reduce((w, q) => w + q.width, 0);
          if (width <= nb.width + 0.5) breaks.push(m[0] + ':' + lines);
          else if (lines > Math.ceil(width / Math.max(nb.width, 1)) + 1)
            breaks.push('LETTERS ' + m[0] + ':' + lines);
        }
      }
      if (nb.width < 6 * fs && n.scrollWidth > nb.width + 1)
        narrow.push(n.className + '=' + Math.round(nb.width / fs * 10) / 10 + 'em');
    }
    const text = r.textContent.replace(/\s+/g, ' ').trim().slice(0, 40);
    out.push({h: Math.round(rb.height), text, breaks, narrow});
  }
  return out;
}
"""
HUB_ROW = r"""
() => [...document.querySelectorAll('.ygrp .rows > .yrow, .ygrp .rows > details.yrow > summary')].map(row => {
  const r = (el) => el && el.getClientRects().length ? el.getBoundingClientRect() : null;
  const icon = r(row.querySelector(':scope > svg.i, :scope > .alogo, :scope > .radio'));
  const lbl = r(row.querySelector('.lbl')), ch = r(row.querySelector(':scope > .ch, :scope > details.dd'));
  const rb = r(row);
  return {text: (row.querySelector('.lbl') || row).textContent.trim().slice(0, 30), h: Math.round(rb.height),
          icon: icon && {top: icon.top, bottom: icon.bottom},
          lbl: lbl && {top: lbl.top, bottom: lbl.bottom, right: lbl.right},
          ch: ch && {left: ch.left, right: ch.right}, right: rb.right, bottom: rb.bottom};
})
"""


def _seed(server) -> str:
    sid = _seed_rows(server)
    _give_categories(server.ark)
    _app(server, "c-claude", "Claude", "https://claude.ai/api/mcp/auth_callback", opened=True)
    _app(server, "c-code", "Claude Code", "http://localhost:33418/callback", opened=True)
    now = int(time.time())
    with server.db.tx() as c:
        c.execute("INSERT INTO watch_lists (sub, name, created_at) VALUES ('user-1', ?, ?)", (LONG_LIST, now))
        c.execute("UPDATE watch_cards SET list_name=? WHERE id='w_one'", (LONG_LIST,))
        c.execute(
            "INSERT INTO watch_cards (id, sub, name, set_code, collector_number, finish, scryfall_id, "
            "created_at) VALUES ('w_long', 'user-1', 'Asmoranomardicadaistinaculdacar', 'cmm', '1234', "
            "'etched', 's-long', ?)",
            (now,),
        )
    return sid


@pytest.mark.parametrize("app", [True, False], ids=["app", "browser"])
def test_every_row_list_reads_at_200_percent_text_on_a_phone(tmp_path: Path, app: bool) -> None:
    from playwright.sync_api import sync_playwright

    exe = _exe()
    server = _server(tmp_path)
    try:
        sid = _seed(server)
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
            kw: dict = {"has_touch": True, "is_mobile": True}
            if app:
                kw["user_agent"] = APP_UA
            ctx = browser.new_context(viewport={"width": 375, "height": 812}, **kw)
            ctx.add_cookies(
                [
                    {"name": "mtg_session", "value": sid, "url": server.base},
                    {"name": "mtg_theme", "value": "dark" if app else "light", "url": server.base},
                ]
            )
            ctx.route(
                re.compile(r"https://cards\.scryfall\.io/.*"),
                lambda r: r.fulfill(content_type="image/png", body=PNG),
            )
            page = ctx.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            for path, sel in PAGES.items():
                open_page(page, f"{server.base}{path}")
                page.evaluate(TEXT_200)
                redrawn(page)
                over = sideways(page)
                assert over <= 0, (path, over)
                rows = page.evaluate(ROWS, [sel, NAMES])
                assert rows, (path, rows)
                for r in rows:
                    where = (path, r["text"])
                    assert r["breaks"] == [], (where, r)
                    assert r["narrow"] == [], (where, r)
                    assert r["h"] <= 400, (where, r["h"])
                if path.startswith("/account") or path == "/collection/lists":
                    for row in page.evaluate(HUB_ROW):
                        assert row["lbl"], row
                        if row["icon"]:
                            assert (
                                row["icon"]["top"] >= row["lbl"]["top"] - 2
                                and row["icon"]["bottom"] <= row["bottom"] + 1
                            ), (path, row)
                        if row["ch"]:
                            assert row["ch"]["left"] >= row["lbl"]["right"] - 1, (path, row)
                            assert row["ch"]["right"] >= row["right"] - 40, (path, row)
            assert errors == [], errors
            browser.close()
    finally:
        server.stop()


def test_the_watchlists_long_names_wrap_by_word_not_by_letter(tmp_path: Path) -> None:
    from playwright.sync_api import sync_playwright

    exe = _exe()
    server = _server(tmp_path)
    try:
        sid = _seed(server)
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
            ctx = browser.new_context(
                viewport={"width": 375, "height": 812}, has_touch=True, is_mobile=True, user_agent=APP_UA
            )
            ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
            ctx.route(
                re.compile(r"https://cards\.scryfall\.io/.*"),
                lambda r: r.fulfill(content_type="image/png", body=PNG),
            )
            page = ctx.new_page()
            open_page(page, f"{server.base}/watchlist")
            page.evaluate(TEXT_200)
            redrawn(page)
            lines = page.evaluate(
                """() => [...document.querySelectorAll('.w-t .gname b, .w-t .tr .t a.wcard')].map(n => {
                  const rg = document.createRange(); rg.selectNodeContents(n);
                  const rects = [...rg.getClientRects()].filter(q => q.width > 0);
                  const tops = new Set(rects.map(q => Math.round(q.top)));
                  return {text: n.textContent.trim(), lines: tops.size, chars: n.textContent.trim().length,
                          row: Math.round(n.closest('.tr').getBoundingClientRect().height)}; })"""
            )
            group = next(x for x in lines if x["text"] == LONG_LIST)
            assert group["lines"] <= 6 and group["row"] <= 400, group
            for x in lines:
                assert x["chars"] / max(x["lines"], 1) >= 6, x
                assert x["row"] <= 400, x
            browser.close()
    finally:
        server.stop()
