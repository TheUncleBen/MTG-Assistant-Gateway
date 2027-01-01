from __future__ import annotations

import pytest

from .test_cardsearch_browser import _chromium, _page
from .test_settings_page_browser import _admin
from .test_suggest_browser import Server
from .waits import expect, frame, open_page

pytest.importorskip("playwright")

NARROW = 44 * 14


@pytest.fixture
def server(tmp_path):
    s = Server(tmp_path, admin_group="mtg-admins")
    s.start()
    try:
        yield s
    finally:
        s.stop()


def test_admin_tabs_are_one_scrolling_row_on_a_phone_and_filters_fill_their_row(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    sid = _admin(server)
    server.db.put_card_model("sol ring", "Sol Ring", "{}", "user-1", 100)
    exe = _chromium()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 390, "light", exe)
        for path in ("/admin", "/admin/models", "/admin/scanner"):
            open_page(page, f"{server.base}{path}")
            nav = page.locator("nav.adm-nav")
            frame(page)
            box = nav.bounding_box()
            assert box and box["height"] <= 44 + 12, (path, box)
            tabs = [t.bounding_box() for t in nav.locator("a").all()]
            assert len(tabs) == 7 and all(tabs)
            assert len({round(t["y"]) for t in tabs}) == 1, tabs
            assert "seg-scroll" in (nav.get_attribute("class") or ""), nav.get_attribute("class")
            cur = nav.locator("a[aria-current]").bounding_box()
            assert cur and cur["x"] >= box["x"] - 1 and cur["x"] + cur["width"] <= box["x"] + box["width"] + 1
            assert nav.evaluate("n => [...n.children].every(a => a.scrollWidth <= a.clientWidth + 1)")
            assert page.evaluate("document.documentElement.scrollWidth") <= 390
        open_page(page, f"{server.base}/admin")
        page.locator("nav.adm-nav a", has_text="Card scanner").click()
        page.wait_for_url("**/admin/scanner")
        open_page(page, f"{server.base}/admin/models")
        tools = page.locator(".amo .ui-tools").bounding_box()
        pick = page.locator(".amo .ui-tools .f .msel-btn").bounding_box()
        assert tools and pick and pick["width"] >= tools["width"] - 2, (tools, pick)
        assert pick["height"] <= 46, pick
        browser.close()

        browser, page, errors2 = _page(p, server, sid, 1280, "light", exe)
        places = []
        for path in ("/admin", "/admin/settings", "/admin/users"):
            open_page(page, f"{server.base}{path}")
            frame(page)
            b = page.locator("nav.adm-nav").bounding_box()
            assert b
            places.append((round(b["x"]), round(b["y"]), round(b["width"])))
        assert len(set(places)) == 1, places
        open_page(page, f"{server.base}/admin/settings")
        form = page.locator(".set-page").bounding_box()
        assert form and form["width"] > NARROW + 400, form
        assert abs(form["x"] - b["x"]) <= 1, (form, b)
        sizes = page.evaluate(
            "() => [...document.querySelectorAll('.set-group h2')].map(h => getComputedStyle(h).fontSize)"
        )
        assert sizes and set(sizes) == {"16.8px"}, sizes
        browser.close()
        assert not errors and not errors2, errors + errors2


def test_account_pages_share_the_narrow_column_title_and_way_back(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    sid = _admin(server)
    exe = _chromium()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1280, "light", exe)
        looks = {}
        for path in ("/account", "/account/details", "/account/assistants", "/account/assistants/default"):
            open_page(page, f"{server.base}{path}")
            h1 = page.locator("main .ui-head h1")
            expect(h1).to_have_count(1)
            looks[path] = page.evaluate(
                """() => { const h = document.querySelector('main .ui-head h1'), cs = getComputedStyle(h);
                  const col = document.querySelector('main .yhub, main .acc').getBoundingClientRect();
                  const r = h.getBoundingClientRect();
                  return [cs.fontSize, cs.fontWeight, cs.marginBottom, Math.round(col.width),
                          Math.round(col.left), Math.round(r.left)]; }"""
            )
        assert len({tuple(v) for v in looks.values()}) == 1, looks
        size, weight, _mb, width, left, h1_left = next(iter(looks.values()))
        assert (size, weight, width) == ("28px", "700", NARROW) and left == h1_left, looks
        assert abs(left - (1280 - left - width)) <= 16, looks
        open_page(page, f"{server.base}/account")
        labels = page.evaluate(
            """() => [...document.querySelectorAll('main .ygrp h2')].filter(h => h.offsetParent).map(h => {
              const cs = getComputedStyle(h);
              return [h.className, cs.fontSize, cs.textTransform, cs.color].join(' '); })"""
        )
        assert labels and len(set(labels)) == 1 and labels[0].startswith("ui-group "), labels
        out = page.locator(".ysignout button")
        box = out.bounding_box()
        mid = page.evaluate(
            """() => { const b = document.querySelector('.ysignout button').getBoundingClientRect();
              const kids = [...document.querySelector('.ysignout button').children]
                .map(k => k.getBoundingClientRect());
              const l = Math.min(...kids.map(k => k.left)), r = Math.max(...kids.map(k => k.right));
              return Math.abs((l + r) / 2 - (b.left + b.right) / 2); }"""
        )
        assert box and abs(box["width"] - NARROW) <= 1 and box["height"] == 44 and mid <= 1, (box, mid)
        open_page(page, f"{server.base}/account/details")
        page.locator("a.ui-back").click()
        page.wait_for_url("**/account")
        browser.close()
        assert not errors, errors


def test_a_guide_topic_is_the_reading_column_beside_its_contents(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    sid = _admin(server)
    exe = _chromium()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1920, "light", exe)
        open_page(page, f"{server.base}/guide/how-export")
        side = page.locator(".guide .gside").bounding_box()
        text = page.locator(".guide .gmain").bounding_box()
        assert side and text and side["x"] + side["width"] <= text["x"]
        assert text["width"] <= NARROW + 1, text
        assert abs(side["x"] - (1920 - text["x"] - text["width"])) <= 24, (side, text)
        assert page.locator(".gsec h1").count() == 1 and page.locator(".gsec h2").count() >= 2
        assert page.locator(".gsec h4").count() == 0
        h2 = page.locator(".gsec h2").first
        h2.hover()
        expect(h2.locator(".anchor")).to_have_css("opacity", "1")
        h2.locator(".anchor").click()
        assert "#" in page.url
        browser.close()
        assert not errors, errors
