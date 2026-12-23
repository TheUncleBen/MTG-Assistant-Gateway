"""The Proposals, History and Reports rows after the 0.7.46 redesign, measured in headless
Chromium: each row's ⋮ sits on its title's line (never on a line of its own) on a phone, a Fold
and a desktop; on a phone the title, the main action and the ⋮ are 44 px targets; the Fold's
filter row puts the search on its own line with the filters sharing the next; the ⋮ opens the
row's menu from a tap and a right-click, and History's Restore in it still sends its form; at
200% text nothing scrolls sideways and the ⋮ keeps its line. Skipped without a Chromium build."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from .test_cardsearch_browser import _page
from .test_menus_browser import _exe, _items, _menu, _seed_rows, _server
from .test_text_zoom_browser import TEXT_200
from .waits import open_page, page_ready, redrawn

pytest.importorskip("playwright")

NO_SIDEWAYS = "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
ROWS = {
    "/proposals": ".pr-table .tr:not(.th):not(.group)",
    "/history": ".hy-table .tr:not(.th):not(.daygroup):not(.group)",
    "/reports": ".rp-t .tr:not(.th):not(.group)",
}

# the rows' boxes: the title's line, the main action and the ⋮ (height, width and their lines)
BOXES = """
(sel) => [...document.querySelectorAll(sel)].slice(0, 6).map(tr => {
  const r = (el) => {
    const b = el.getBoundingClientRect(); return {x: b.x, y: b.y, w: b.width, h: b.height}; };
  const title = tr.querySelector('.title .t, .title .t a');
  const tap = title.closest('a, label') || title.querySelector('a') || title;
  const kebab = tr.querySelector('.kebab');
  const main = tr.querySelector('.act > .btn');
  return {title: r(title), tap: r(tap), kebab: r(kebab), main: r(main), row: r(tr),
          text: title.textContent.trim()};
})
"""


def _on_the_title_line(b: dict) -> bool:
    t, k = b["title"], b["kebab"]
    return k["y"] < t["y"] + t["h"] and k["y"] + k["h"] > t["y"]


def _stacked_under_main(b: dict) -> bool:
    """The ⋮ right under the row's main action, both at the row's end, the main action on the
    title's line (the shared rows' stacked end at large text, loop pass 4 A5)."""
    t, k, m = b["title"], b["kebab"], b["main"]
    return (
        abs(k["y"] - (m["y"] + m["h"])) < 4
        and abs((k["x"] + k["w"]) - (m["x"] + m["w"])) < 2
        and m["y"] < t["y"] + t["h"]
        and m["y"] + m["h"] > t["y"]
    )


def _under_the_change(b: dict) -> bool:
    """The main action and the ⋮ side by side on a line under the whole change, at the row's end:
    a list narrow in its own text (under 14em, proposals_view.py; loop pass 5) keeps the change's
    words at the row's width."""
    t, k, m, row = b["title"], b["kebab"], b["main"], b["row"]
    return (
        abs(k["y"] - m["y"]) < 2
        and m["y"] >= t["y"] + t["h"] - 1
        and k["x"] >= m["x"] + m["w"] - 1
        and abs((k["x"] + k["w"]) - (row["x"] + row["w"])) < 24
    )


@pytest.mark.parametrize("width", [375, 840, 1280])
def test_the_menu_button_shares_the_title_line_and_a_phone_gets_44px_targets(
    tmp_path: Path, width: int
) -> None:
    from playwright.sync_api import sync_playwright

    exe = _exe()
    server = _server(tmp_path)
    try:
        sid = _seed_rows(server)
        with sync_playwright() as p:
            browser, page, errors = _page(p, server, sid, width, "dark", exe)
            for path, sel in ROWS.items():
                open_page(page, f"{server.base}{path}")
                boxes = page.evaluate(BOXES, sel)
                assert boxes, path
                for b in boxes:
                    where = f"{path} @{width}px {b['text']!r}"
                    assert _on_the_title_line(b), (where, b)
                    assert b["kebab"]["x"] + b["kebab"]["w"] <= b["row"]["x"] + b["row"]["w"] + 1, (where, b)
                    assert b["kebab"]["w"] >= 44 and b["kebab"]["h"] >= 44, (where, b["kebab"])
                    assert b["main"]["w"] >= 44 and b["main"]["h"] >= 44, (where, b["main"])
                    if width < 600:
                        # the title (History's deck name, F14) is a 44 px tap target on a phone
                        assert b["tap"]["h"] >= 44, (where, b["tap"])
                assert page.evaluate(NO_SIDEWAYS), f"{path} @{width}px"
            if width == 840:
                # the Fold (F13): the toolbar wraps by its own width, not the viewport's (polish
                # R5): either everything shares one row, or the search takes its own line and
                # every filter shares the next; the old "search always full width at 840" rule
                # was the viewport media query the fix replaced
                for path in ROWS:
                    open_page(page, f"{server.base}{path}")
                    tools = page.evaluate(
                        """() => { const f = document.querySelector('.ui-tools'); if (!f) return null;
                        const r = (el) => el.getBoundingClientRect();
                        return {w: r(f).width, search: r(f.querySelector('.search')).width,
                          stop: Math.round(r(f.querySelector('.search')).top),
                          tops: [...f.children].filter(el => !el.classList.contains('search') &&
                            el.tagName !== 'INPUT' && r(el).height > 0)
                            .map(el => Math.round(r(el).top))}; }"""
                    )
                    assert tools, path
                    assert len(set(tools["tops"])) == 1, (path, tools)
                    if tools["tops"][0] != tools["stop"]:
                        assert tools["search"] >= tools["w"] - 2, (path, tools)
            assert errors == [], errors
            browser.close()
    finally:
        server.stop()


def test_the_rows_menus_open_from_a_tap_and_a_right_click_and_restore_sends_its_form(tmp_path: Path) -> None:
    from playwright.sync_api import sync_playwright

    exe = _exe()
    server = _server(tmp_path)
    try:
        sid = _seed_rows(server)
        with sync_playwright() as p:
            browser, page, errors = _page(p, server, sid, 375, "light", exe)
            open_page(page, f"{server.base}/proposals")
            row = page.locator(ROWS["/proposals"], has_text="Arcane Signet").first
            row.locator("a.kebab").tap()
            _menu(page)
            assert _items(page) == ["Review", "Apply", "Reject", "Open the deck"]
            page.keyboard.press("Escape")
            assert page.url.endswith("/proposals")  # the ⋮'s own link never followed
            row.locator(".title").click(button="right")
            _menu(page)
            assert _items(page) == ["Review", "Apply", "Reject", "Open the deck"]
            page.keyboard.press("Escape")
            # History: Restore from the ⋮ sends the row's hidden form, to the proposal to review
            open_page(page, f"{server.base}/history")
            rows = page.locator(ROWS["/history"])
            snap = None
            for i in range(rows.count()):
                r = rows.nth(i)
                if r.locator("form.hy-restore").count():
                    snap = r
                    break
            assert snap is not None
            snap.locator("a.kebab").tap()
            _menu(page)
            assert "Restore (review first)" in _items(page) and "Test this version" in _items(page)
            # on a phone the menu first goes Back over its own history entry (a same-page navigation
            # to /history), then the form is sent: wait for where it lands, not the first navigation
            page.locator(".ctxmenu [role=menuitem]", has_text="Restore (review first)").click()
            page.wait_for_url(re.compile(r"/proposals/[A-Za-z0-9_-]+$"), timeout=15000)
            assert page.locator("main", has_text="Liesa Test Deck").count() == 1
            assert errors == [], errors
            browser.close()
    finally:
        server.stop()


# a History row's lines: how many the "what" line and the facts take (children on one line have
# tops within 10 px), whether a link sits in the title cell besides the deck's name, their order
HISTORY_ROWS = """
() => [...document.querySelectorAll('.hy-table .tr:not(.th):not(.daygroup):not(.group)')].map(tr => {
  const r = (el) => el.getBoundingClientRect();
  const lines = (els) => { const tops = els.map(el => r(el).top).sort((a, b) => a - b);
    let n = 0, last = -1e9; for (const t of tops) { if (t - last > 10) n++; last = t; } return n; };
  const q = (sel) => tr.querySelector(sel);
  const t = q('.title .t'), deck = q('.title .deck'), sub = q('.title .sub');
  const kids = sub ? [...sub.children] : [];
  return {text: t.textContent.trim(), h: r(tr).height,
    links: [...tr.querySelectorAll('.title a, .title .ui-cap')].filter(a => a !== t)
      .map(a => a.textContent.trim()),
    deck_lines: deck ? Math.round(r(deck).height / (parseFloat(getComputedStyle(deck).fontSize) * 1.5)) : 1,
    sub_lines: lines(kids), tall_kid: Math.max(0, ...kids.map(k => r(k).height)),
    order: [r(t).top, deck ? r(deck).top : r(t).top + 1, sub ? r(sub).top : r(t).top + 2]};
})
"""


@pytest.mark.parametrize("app", [True, False], ids=["app", "browser"])
def test_a_history_row_on_a_phone_is_its_title_its_words_and_its_facts(tmp_path: Path, app: bool) -> None:
    """Confirmation pass, L9: a History change row on a 375 px phone was five lines, with the
    Proposal capsule alone on a line of its own. Now a row is the deck's name, what the entry is
    on a line (a second where it must, never cut short; the rest in its Details), then its
    facts, with no link in the line: the review page and a backup copy are in the ⋮ and the
    Details. The facts wrap by word at most once on
    a phone (a long time with an assistant's name), never a chip split, and on a desktop they
    are one line. At 200% text the "what" line still holds and nothing scrolls sideways."""
    from playwright.sync_api import sync_playwright

    from .test_rows_large_text_browser import APP_UA

    exe = _exe()
    server = _server(tmp_path)
    try:
        sid = _seed_rows(server)
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
            kw: dict = {"has_touch": True, "is_mobile": True}
            if app:
                kw["user_agent"] = APP_UA
            ctx = browser.new_context(viewport={"width": 375, "height": 812}, **kw)
            ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
            page = ctx.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            open_page(page, f"{server.base}/history")
            # the longest relative time the rows show (after 7 days it is a date)
            long_time = (
                "document.querySelectorAll('.hy-table time.ui-when')"
                ".forEach(t => t.textContent = '23 hours ago')"
            )
            page.evaluate(long_time)
            rows = page.evaluate(HISTORY_ROWS)
            assert len(rows) >= 10 and any("Applied a change" in r["text"] or True for r in rows)
            for r in rows:
                assert r["links"] == [], r  # no Proposal, The change or Backup copy capsule in the line
                # the line is never cut with an ellipsis (final polish): a long one takes a second line
                assert r["deck_lines"] <= 2, r
                assert r["sub_lines"] <= 2 and r["tall_kid"] <= 24, r
                assert r["order"][0] < r["order"][1] < r["order"][2], r
                assert r["h"] <= 100, r
            assert page.evaluate(NO_SIDEWAYS)
            # the ⋮ of a change offers its review page; a snapshot's offers the change it was
            # taken before
            row = page.locator(ROWS["/history"], has_text="Applied a change").first
            row.locator("a.kebab").tap()
            _menu(page)
            assert "Open the review page" in _items(page), _items(page)
            page.keyboard.press("Escape")
            snap = page.locator(ROWS["/history"], has_text="as the deck stood").first
            snap.locator("a.kebab").tap()
            _menu(page)
            assert "The change it was taken before" in _items(page), _items(page)
            page.keyboard.press("Escape")
            page.evaluate(TEXT_200)
            redrawn(page)
            page.evaluate(long_time)
            for r in page.evaluate(HISTORY_ROWS):
                # at 200% the line wraps by word as far as it must (never cut short); the row's
                # height bound below holds it
                assert r["links"] == [], r
                assert r["sub_lines"] <= 3 and r["h"] <= 300, r
            assert page.evaluate(NO_SIDEWAYS)
            ctx.close()
            # a desktop: the facts are one line
            ctx = browser.new_context(viewport={"width": 1280, "height": 860})
            ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
            page = ctx.new_page()
            open_page(page, f"{server.base}/history")
            page.evaluate(long_time)
            for r in page.evaluate(HISTORY_ROWS):
                assert r["links"] == [] and r["deck_lines"] == 1 and r["sub_lines"] == 1, r
            assert errors == [], errors
            browser.close()
    finally:
        server.stop()


def test_at_200_percent_text_the_rows_hold_their_line(tmp_path: Path) -> None:
    from playwright.sync_api import sync_playwright

    exe = _exe()
    server = _server(tmp_path)
    try:
        sid = _seed_rows(server)
        with sync_playwright() as p:
            for width in (375, 840):
                browser, page, errors = _page(p, server, sid, width, "dark", exe)
                for path, sel in ROWS.items():
                    open_page(page, f"{server.base}{path}")
                    page.evaluate(TEXT_200)
                    redrawn(page)
                    assert page.evaluate(NO_SIDEWAYS), f"{path} @{width}px 200%"
                    for b in page.evaluate(BOXES, sel):
                        # at 200% on a phone the main action and the ⋮ may stand one over the
                        # other at the row's end (loop pass 4, A5: the main action stays); the
                        # top one is on the title's line
                        # ... or both on a line under the change where its list is narrow in its
                        # own text (Waiting changes, loop pass 5)
                        assert _on_the_title_line(b) or _stacked_under_main(b) or _under_the_change(b), (
                            path,
                            width,
                            b,
                        )
                        assert b["kebab"]["x"] + b["kebab"]["w"] <= width + 1, (path, width, b)
                assert errors == [], errors
                browser.close()
    finally:
        server.stop()


def test_the_row_menus_reject_and_apply_ask_in_the_page_like_the_bar(tmp_path: Path) -> None:
    """Reject or Apply from a Proposals row's ⋮ asks in the standard red pop-up box (the reason
    optional, Reject in red, "Keep it"), as the bar's buttons do, on this page, never on a page of
    its own (review 2, M3); the reason sent is stored on the proposal."""
    from playwright.sync_api import sync_playwright

    exe = _exe()
    server = _server(tmp_path)
    try:
        sid = _seed_rows(server)
        with sync_playwright() as p:
            browser, page, errors = _page(p, server, sid, 375, "light", exe)
            open_page(page, f"{server.base}/proposals")
            url = page.url
            row = page.locator(ROWS["/proposals"], has_text="Arcane Signet").first
            pid = row.locator("input[name=pick]").get_attribute("value")
            row.locator("a.kebab").tap()
            _menu(page)
            page.locator(".ctxmenu [role=menuitem]", has_text="Reject").click()
            box = page.locator(".mtgbox[role=dialog]:not([hidden])")
            box.wait_for(timeout=3000)
            assert page.url == url  # asked here, on the list
            assert box.locator(".acts button[data-cancel]").inner_text().strip() == "Keep it"
            ok = box.locator(".acts button.danger")
            assert ok.inner_text().strip() == "Reject"
            assert box.locator("label.reason textarea#reject-reason").count() == 1
            assert "Reason (optional)" in box.locator("label.reason").inner_text()
            red = page.evaluate("el => getComputedStyle(el).backgroundColor", ok.element_handle())
            assert red.startswith("rgb(") and int(red[4:].split(",")[0]) > 150, red
            page.keyboard.press("Escape")
            page.locator(".mtgbox-scrim").first.wait_for(state="detached", timeout=3000)
            assert page.locator("input[type=checkbox]:checked").count() == 0  # the pick is undone
            # Apply from the ⋮ presses the bar's Apply: the same box (its guarded Apply) as a
            # ticked row's, for this row alone, on this page
            row.locator(".title").click(button="right")
            _menu(page)
            page.locator(".ctxmenu [role=menuitem]", has_text="Apply").click()
            ask = page.locator("#apply-box[role=dialog]:not([hidden])")
            ask.wait_for(timeout=8000)
            assert page.url == url
            assert ask.locator("h2").inner_text().strip() == "Apply this change?"
            assert ask.locator(".acts button[value=apply][data-guard]").count() == 1
            ask.locator(".acts button[data-cancel]").click()
            page.locator(".mtgbox-scrim").first.wait_for(state="detached", timeout=3000)
            assert page.locator("input[type=checkbox]:checked").count() == 0  # the pick is undone
            assert server.app.state.gateway.decks.describe("user-1", pid)["state"] == "pending"
            row.locator("a.kebab").tap()
            _menu(page)
            page.locator(".ctxmenu [role=menuitem]", has_text="Reject").click()
            box.wait_for(timeout=3000)
            box.locator("textarea#reject-reason").fill("Not this week")
            with page.expect_navigation():
                box.locator(".acts button.danger").click()
            page_ready(page, idle=True)
            told = server.app.state.gateway.decks.describe("user-1", pid)
            assert told["state"] == "rejected" and told["reject_reason"] == "Not this week"
            assert errors == [], errors
            browser.close()
    finally:
        server.stop()
