from __future__ import annotations

import json
import re

import pytest

from .test_cardsearch_browser import _chromium
from .test_cardview_browser import PNG
from .test_editor_browser import _link
from .test_suggest_browser import Server, server  # noqa: F401
from .waits import open_page, redrawn, reload_page, settled, sideways, sized

pytest.importorskip("playwright")

WIDTHS = [344, 390, 810, 1280]
APP_UA = (
    "Mozilla/5.0 (Linux; Android 14; SM-F956B) AppleWebKit/537.36 Chrome/124.0 Mobile Safari/537.36 "
    "MTGAssistant/0.7.36"
)
CARD = json.dumps(
    {
        "name": "Sol Ring",
        "set": "cmr",
        "collector_number": "472",
        "scryfall_id": "sol-ring-cmr",
        "oracle_id": "sol-ring",
        "image_small": "",
        "finishes": ["nonfoil", "foil"],
    }
)
ITEMS = (
    "() => { const s = window.__scan; s.state.items = ["
    "  {quantity: 2, name: 'Sol Ring', status: 'exact', note: '', card: " + CARD + "},"
    "  {quantity: 1, name: 'Cultivate', status: 'not_found', note: '', card: null}];"
    " s.showTab('list'); }"
)
PENDING = (
    "() => { window.__scan.state.pending = {status: 'exact', quantity: 1, card: " + CARD + "};"
    " window.__scan.showTab('camera'); }"
)
MEASURE = """
([touch, bars]) => {
  const app = document.querySelector('#scan-app');
  const out = {problems: []};
  const vis = (el) => { const r = el.getBoundingClientRect(); const cs = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && !el.closest('[hidden]'); };
  const oneRow = (sel) => {
    const bar = app.querySelector(sel); if (!bar) { out.problems.push(sel + ' missing'); return; }
    const kids = [...bar.children].filter((k) => vis(k) && getComputedStyle(k).position !== 'absolute');
    const b = bar.getBoundingClientRect(), cy = b.top + b.height / 2;
    for (const k of kids) {
      const r = k.getBoundingClientRect();
      const off = Math.abs(r.top + r.height / 2 - cy) > 2;
      if (off) out.problems.push(sel + ': ' + (k.id || k.className) + ' off the row');
    }
    if (b.height > 100) out.problems.push(sel + ' is ' + b.height + 'px tall');
    if (b.right > document.documentElement.clientWidth + 1) out.problems.push(sel + ' runs past the window');
  };
  if (bars) {
    oneRow('.scan-opts'); oneRow('.controls');
    const sh = app.querySelector('#shutter'), bar = app.querySelector('.controls');
    const r = sh.getBoundingClientRect(), b = bar.getBoundingClientRect();
    if (Math.abs(r.width - r.height) > 1) out.problems.push('capture button ' + r.width + 'x' + r.height);
    const dx = Math.abs((r.left + r.width / 2) - (b.left + b.width / 2));
    if (dx > 2) out.problems.push('capture button off centre');
    const fill = getComputedStyle(sh).backgroundColor;
    if (fill !== 'rgb(250, 137, 13)') out.problems.push('capture button not orange');
  }
  const de = document.documentElement;
  const over = de.scrollWidth - de.clientWidth;
  if (over > 0) out.problems.push('scrolls sideways by ' + over + 'px');
  const text = app.textContent;
  if (/\\p{Extended_Pictographic}/u.test(text)) out.problems.push('emoji in the page');
  for (const el of app.querySelectorAll('button, label, span')) {
    const t = el.textContent.trim();
    const glyph = /^[\\u00d7\\u2715\\u26a1\\u2600\\u21ba\\u25be]$/.test(t);
    if (glyph) out.problems.push('glyph icon ' + t + ' in ' + el.className);
  }
  if (/Signed in as/.test(text)) out.problems.push('"Signed in as" is on the page');
  const targets = 'button, a.btn, label.btn, [role=tab], input:not([type=hidden]):not([type=range]),'
    + ' .sessions a';
  if (touch) for (const el of app.querySelectorAll(targets)) {
    if (!vis(el) || el.matches('.sr, .tlink')) continue;
    const r = el.getBoundingClientRect();
    const wide = el.tagName === 'INPUT' || el.tagName === 'A' || r.width >= 43.5;
    if (r.height < 43.5 || !wide) {
      const what = el.id || el.className || el.textContent.trim().slice(0, 20);
      out.problems.push('target ' + Math.round(r.width) + 'x' + Math.round(r.height) + ': ' + what);
    }
  }
  out.orange = [...app.querySelectorAll('button, .btn, label.btn')]
    .filter((el) => vis(el) && getComputedStyle(el).backgroundColor === 'rgb(250, 137, 13)')
    .map((el) => el.id || el.textContent.trim());
  return out;
}
"""


def _clear(color: str) -> bool:
    return (
        color == "transparent"
        or color.startswith("rgba(")
        and color.rstrip(")").split(",")[-1].strip() == "0"
    )


def _open(p, exe, srv: Server, sid: str, width: int, app: bool, scheme: str):
    touch = width < 1024 or app
    kw: dict = {"viewport": {"width": width, "height": 860}, "has_touch": touch, "is_mobile": touch}
    kw["color_scheme"] = scheme
    if app:
        kw["user_agent"] = APP_UA
    browser = p.chromium.launch(
        executable_path=exe,
        args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--no-sandbox"],
    )
    ctx = browser.new_context(**kw)
    ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": srv.base}])
    ctx.grant_permissions(["clipboard-read", "clipboard-write", "camera"])
    if app:
        ctx.add_init_script("window.MtgNative = {openCamera: function () { window.__opened = 1; }};")
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    open_page(page, f"{srv.base}/scan", idle=False)
    page.wait_for_function("() => window.__scan && window.__scan.showTab")
    return browser, page, errors, touch


def _style(loc, prop: str) -> str:
    return loc.evaluate(f"e => getComputedStyle(e).{prop}")


@pytest.mark.parametrize("app", [False, True], ids=["browser", "app"])
@pytest.mark.parametrize("width", WIDTHS)
def test_one_column_one_row_bars_and_a_round_centred_capture_button(
    server: Server,  # noqa: F811
    width: int,
    app: bool,
) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    with sync_playwright() as p:
        for scheme in ("light", "dark"):
            browser, page, errors, touch = _open(p, exe, server, server.sign_in(), width, app, scheme)
            problems: list[str] = []
            where = f"{width}px {'app' if app else 'browser'} {scheme}"
            assert "ui-narrow" in (page.locator("main.wrap").get_attribute("class") or "")
            assert page.evaluate(
                "() => { const m = document.querySelector('main.wrap'), c = getComputedStyle(m);"
                " const pad = parseFloat(c.paddingLeft) + parseFloat(c.paddingRight);"
                " return m.clientWidth - pad <= 44 * 14 + 1; }"
            )
            assert page.evaluate(
                "() => { const e = ['.scan-opts', '#camera', '#cam-hint'].map((s) =>"
                " document.querySelector(s).getBoundingClientRect());"
                " return e.every((r, i) => !i || r.top >= e[i - 1].bottom); }"
            )
            assert page.locator(".scan-opts > :last-child").get_attribute("id") == "auto-switch"
            assert page.locator("#open-phone-camera").count() == (1 if app else 0)
            box, clear = (
                page.locator(".setbox").bounding_box(),
                page.locator(".setbox .clear").bounding_box(),
            )
            assert box["x"] < clear["x"], (box, clear)
            assert clear["x"] + clear["width"] <= box["x"] + box["width"] + 0.5, (box, clear)
            assert page.locator("#set-lock").get_attribute("title") == "Set code, blank for any"
            tabs = (
                ("camera", ["shutter"]),
                ("list", ["save-btn"]),
                ("type", ["Resolve list"]),
                ("sessions", []),
            )
            for tab, orange in tabs:
                if tab == "list":
                    page.evaluate(ITEMS)
                else:
                    page.evaluate(f"() => window.__scan.showTab('{tab}')")
                m = page.evaluate(MEASURE, [touch, tab == "camera"])
                problems += [f"{where} {tab}: {x}" for x in m["problems"]]
                if m["orange"] != orange:
                    problems.append(f"{where} {tab}: orange buttons {m['orange']}, expected {orange}")
            page.evaluate(PENDING)
            m = page.evaluate(MEASURE, [touch, True])
            problems += [f"{where} camera with a result: {x}" for x in m["problems"]]
            if m["orange"] != ["shutter"]:
                problems.append(f"{where} camera with a result: orange buttons {m['orange']}")
            page.evaluate(ITEMS)
            btn = page.locator("button:has-text('New scan')")
            assert _clear(_style(btn, "backgroundColor"))
            btn.click()
            bar = page.locator(".mtgbox")
            assert (
                _style(bar.locator("button:has-text('Start new scan')"), "backgroundColor")
                == "rgb(192, 24, 43)"
            )
            settled(page)
            if touch:
                for b in bar.locator("button").all():
                    assert b.bounding_box()["height"] >= 43.5
            bar.locator("button:has-text('Cancel')").click()
            assert problems == [], "\n".join(problems)
            assert errors == [], errors
            browser.close()


def test_a_saved_scan_is_named_never_numbered(server: Server) -> None:  # noqa: F811
    from playwright.sync_api import expect, sync_playwright

    exe = _chromium()
    with sync_playwright() as p:
        browser, page, errors, _ = _open(p, exe, server, server.sign_in(), 390, False, "dark")
        page.evaluate(ITEMS)
        page.fill("#session-name", "Trade binder")
        page.get_by_role("button", name="Save scan").click()
        expect(page.locator("#list-msg .notice.ok")).to_contain_text("Saved as Trade binder")
        assert "scan_" not in page.locator("#list-msg").inner_text()
        assert page.locator("#summary").inner_text().endswith("saved as Trade binder")
        assert errors == []
        browser.close()


def _menu_items(page) -> list[str]:
    return page.locator(".ctxmenu.scan-menu [role=menuitem]").evaluate_all(
        "els => els.map(e => e.getAttribute('aria-label') || e.textContent.trim())"
    )


@pytest.mark.parametrize("width", [390, 1280])
def test_the_list_cards_menu_opens_every_way_and_its_items_work(server: Server, width: int) -> None:  # noqa: F811
    from playwright.sync_api import expect, sync_playwright

    exe = _chromium()
    with sync_playwright() as p:
        browser, page, errors, touch = _open(p, exe, server, server.sign_in(), width, False, "light")
        page.evaluate(ITEMS)
        rows = page.locator("ul.items > li")
        expect(rows).to_have_count(2)
        menu = page.locator(".ctxmenu.scan-menu")
        rows.first.locator(".name > span").first.click(button="right")
        expect(menu).to_be_visible()
        assert menu.locator(".head").inner_text() == "Sol Ring"
        assert _menu_items(page) == [
            "Open card",
            "Add to deck…",
            "Add to binder",
            "Watch this card",
            "Printings…",
            "One fewer",
            "One more",
            "Copy name",
            "Open on Scryfall",
            "Remove",
        ]
        add = menu.locator("a[role=menuitem]", has_text="Add to deck…")
        assert add.get_attribute("href") == "/cards?q=Sol%20Ring"
        assert page.evaluate("() => document.body.hasAttribute('data-watchlist')")
        page.keyboard.press("Escape")
        expect(menu).to_have_count(0)
        page.evaluate("() => document.body.removeAttribute('data-watchlist')")
        rows.first.locator(".name > span").first.click(button="right")
        expect(menu).to_be_visible()
        assert _menu_items(page)[:4] == ["Open card", "Add to deck…", "Add to binder", "Printings…"]
        page.evaluate("() => document.body.setAttribute('data-watchlist', '')")
        page.keyboard.press("Escape")
        expect(menu).to_have_count(0)
        rows.first.locator(".name > span").first.click(button="right")
        expect(menu).to_be_visible()
        if width < 600:
            box = menu.bounding_box()
            assert box["x"] == 0 and abs(box["y"] + box["height"] - 860) < 1, box
            assert page.locator(".cs-scrim").is_visible()
        menu.get_by_role("menuitem", name="One more").click()
        expect(menu).to_be_visible()
        expect(rows.first.locator("input[type=number]")).to_have_value("3")
        expect(page.locator("#list-badge")).to_have_text("4")
        scry = menu.locator("a[role=menuitem]", has_text="Open on Scryfall")
        assert "scryfall.com" in (scry.get_attribute("href") or "")
        assert scry.get_attribute("target") == "_blank"
        page.keyboard.press("Escape")
        expect(menu).to_have_count(0)
        assert page.evaluate("() => document.activeElement.className") == "kebab"
        rows.first.locator(".kebab").click()
        expect(menu).to_be_visible()
        menu.get_by_role("menuitem", name="Copy name").click()
        expect(menu).to_have_count(0)
        assert page.evaluate("() => navigator.clipboard.readText()") == "Sol Ring"
        expect(page.locator(".toast.cards-toast")).to_contain_text("Name copied.")
        rows.nth(1).locator(".kebab").focus()
        page.keyboard.press("Shift+F10")
        expect(menu).to_be_visible()
        assert menu.locator(".head").inner_text() == "Cultivate"
        assert "Printings…" not in _menu_items(page)
        page.keyboard.press("Escape")
        rows.first.locator(".kebab").click()
        menu.get_by_role("menuitem", name="Printings…").click()
        expect(page.locator("#picker[role=dialog]")).to_be_visible()
        page.keyboard.press("Escape")
        expect(page.locator("#picker")).to_have_count(0)
        rows.nth(1).locator(".kebab").click()
        menu.get_by_role("menuitem", name="Remove").click()
        expect(rows).to_have_count(1)
        expect(page.locator("#list-badge")).to_have_text("3")
        assert page.evaluate("() => window.__scan.state.items.map((i) => i.name)") == ["Sol Ring"]
        toast = page.locator(".toast.cards-toast")
        expect(toast).to_contain_text("Removed Cultivate.")
        undo = toast.locator("button", has_text="Undo")
        box = undo.bounding_box()
        assert box and (box["height"] >= 44 or not touch), box
        undo.click()
        expect(rows).to_have_count(2)
        expect(page.locator("#list-badge")).to_have_text("4")
        assert page.evaluate("() => window.__scan.state.items.map((i) => [i.name, i.quantity])") == [
            ["Sol Ring", 3],
            ["Cultivate", 1],
        ]
        expect(page.locator(".toast.cards-toast")).to_contain_text("Cultivate is back in the list.")
        assert errors == []
        browser.close()


def test_a_press_and_hold_opens_the_cards_menu_and_leaves_nothing_stuck(server: Server) -> None:  # noqa: F811
    from playwright.sync_api import expect, sync_playwright

    exe = _chromium()
    with sync_playwright() as p:
        browser, page, errors, _ = _open(p, exe, server, server.sign_in(), 390, True, "dark")
        page.evaluate(ITEMS)
        row = page.locator("ul.items > li").first
        box = row.locator(".name").bounding_box()
        x, y = box["x"] + 20, box["y"] + box["height"] / 2
        cdp = page.context.new_cdp_session(page)
        cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
        row.evaluate(
            """(r) => { const dt = new DataTransfer();
                 const ev = new DragEvent("dragstart", {bubbles: true, cancelable: true, dataTransfer: dt});
                 r.dispatchEvent(ev);
               }"""
        )
        cdp.send("Input.dispatchTouchEvent", {"type": "touchCancel", "touchPoints": []})
        row.evaluate(
            """(r, xy) => r.dispatchEvent(new MouseEvent("contextmenu",
                {bubbles: true, cancelable: true, clientX: xy[0], clientY: xy[1]}))""",
            [x, y],
        )
        menu = page.locator(".ctxmenu.scan-menu")
        expect(menu).to_have_count(1)
        assert menu.locator(".head").inner_text() == "Sol Ring"
        assert _style(row, "opacity") == "1" and (row.get_attribute("class") or "") == ""
        page.go_back()
        expect(menu).to_have_count(0)
        assert page.url.endswith("/scan")
        page.locator("ul.items > li").nth(1).locator(".kebab").tap()
        expect(menu).to_be_visible()
        assert menu.locator(".head").inner_text() == "Cultivate"
        page.touchscreen.tap(10, 10)
        expect(menu).to_have_count(0)
        assert errors == []
        browser.close()


@pytest.mark.parametrize("width", [390, 1280])
def test_the_saved_scans_menu_opens_renames_and_deletes(server: Server, width: int) -> None:  # noqa: F811
    from playwright.sync_api import expect, sync_playwright

    exe = _chromium()
    with sync_playwright() as p:
        browser, page, errors, _ = _open(p, exe, server, server.sign_in(), width, False, "dark")
        page.evaluate(
            """async () => { const a = window.__scan.api;
                 await a('/scan/api/sessions', 'POST',
                   {name: 'Binder one', items: [{quantity: 1, name: 'Sol Ring', status: 'exact'}]});
                 await a('/scan/api/sessions', 'POST',
                   {name: 'Binder two', items: [{quantity: 2, name: 'Cultivate', status: 'exact'}]});
                 window.__scan.showTab('sessions'); }"""
        )
        rows = page.locator("ul.sessions > li")
        expect(rows).to_have_count(2)
        menu = page.locator(".ctxmenu.scan-menu")
        first = rows.filter(has_text="Binder one")
        first.locator("strong").click(button="right")
        expect(menu).to_be_visible()
        assert _menu_items(page) == ["Open", "Rename…", "Delete…"]
        menu.get_by_role("menuitem", name="Rename…").click()
        box = page.locator(".mtgbox[role=dialog]")
        expect(box).to_be_visible()
        assert page.evaluate("() => document.activeElement.id") == "rename-input"
        settled(page)
        if width < 600:
            b = box.bounding_box()
            bar = page.locator(".tabbar").bounding_box()
            assert abs(b["y"] + b["height"] - bar["y"]) < 1, (b, bar)
        page.keyboard.press("Escape")
        expect(box).to_have_count(0)
        first.locator(".kebab").click()
        menu.get_by_role("menuitem", name="Rename…").click()
        page.fill("#rename-input", "Trade binder")
        box.get_by_role("button", name="Rename").click()
        expect(box).to_have_count(0)
        expect(rows.filter(has_text="Trade binder")).to_have_count(1)
        expect(rows.filter(has_text="Binder one")).to_have_count(0)
        rows.filter(has_text="Binder two").locator(".kebab").click()
        menu.get_by_role("menuitem", name="Delete…").click()
        bar = page.locator(".mtgbox")
        expect(bar).to_contain_text("Delete “Binder two”?")
        bar.get_by_role("button", name="Cancel").click()
        expect(rows).to_have_count(2)
        rows.filter(has_text="Binder two").locator(".kebab").click()
        menu.get_by_role("menuitem", name="Delete…").click()
        bar.get_by_role("button", name="Delete").click()
        expect(rows).to_have_count(1)
        db = rows.first.locator(".btn-outline-danger")
        assert db.get_attribute("aria-label") == "Delete Trade binder"
        page.mouse.move(0, 0)
        page.wait_for_function(
            "e => { const c = getComputedStyle(e).backgroundColor; return c === 'transparent'"
            " || /,\\s*0\\)$/.test(c) }",
            arg=db.element_handle(),
        )
        assert _clear(_style(db, "backgroundColor"))
        rows.first.locator(".kebab").click()
        menu.get_by_role("menuitem", name="Open").click()
        expect(page.locator("#session-name")).to_have_value("Trade binder")
        expect(page.locator("ul.items > li")).to_have_count(1)
        assert errors == []
        browser.close()


@pytest.mark.parametrize("width", [344, 1280])
def test_the_card_size_switch_sizes_the_list_pictures_and_the_picker_tiles(
    server: Server,  # noqa: F811
    width: int,
) -> None:
    from playwright.sync_api import expect, sync_playwright

    exe = _chromium()
    with sync_playwright() as p:
        browser, page, errors, touch = _open(p, exe, server, server.sign_in(), width, False, "light")
        page.route(
            re.compile(r"https://cards\.scryfall\.io/.*"),
            lambda r: r.fulfill(status=200, content_type="image/png", body=PNG),
        )
        page.evaluate(
            """async () => {
                 const s = window.__scan;
                 const body = {cards: [{name: 'Sol Ring'}]};
                 const res = (await s.api('/scan/api/resolve', 'POST', body)).cards[0];
                 s.state.items = []; s.addItem(res, 2); s.showTab('list'); }"""
        )
        rows = page.locator("ul.items > li")
        expect(rows).to_have_count(1)
        switch = page.locator(".list-tools .sizeseg")
        assert switch.is_visible()
        assert page.get_attribute(".list-tools [data-card-size-set=m]", "aria-pressed") == "true"
        medium = rows.first.locator("img:not(.img-broken), .thumb, .img-fallback").first.bounding_box()[
            "width"
        ]
        with page.expect_response("**/api/v1/prefs"):
            page.locator(".list-tools [data-card-size-set=l]").click()
        assert page.get_attribute("html", "data-card-size") == "l"
        large = rows.first.locator("img:not(.img-broken), .thumb, .img-fallback").first.bounding_box()[
            "width"
        ]
        assert large > medium * 1.2, (medium, large)
        with page.expect_response("**/api/v1/prefs"):
            page.locator(".list-tools [data-card-size-set=s]").click()
        small = rows.first.locator("img:not(.img-broken), .thumb, .img-fallback").first.bounding_box()[
            "width"
        ]
        assert small < medium, (medium, small)
        over = sideways(page)
        assert over <= 0
        page.locator("ul.items .setbtn").first.click()
        page.wait_for_selector("#picker .tile")
        assert page.get_attribute("#picker .sheet-tools [data-card-size-set=s]", "aria-pressed") == "true"
        tile_s = page.locator("#picker .tile").first.bounding_box()["width"]
        with page.expect_response("**/api/v1/prefs"):
            page.locator("#picker .sheet-tools [data-card-size-set=l]").click()
        tile_l = page.locator("#picker .tile").first.bounding_box()["width"]
        assert tile_l > tile_s * 1.3, (tile_s, tile_l)
        over = sideways(page)
        assert over <= 0
        assert errors == []
        browser.close()


def test_photo_always_chooses_a_picture(server: Server) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    with sync_playwright() as p:
        browser, page, errors, _ = _open(p, exe, server, server.sign_in(), 390, False, "light")
        file = page.locator("#photo-file")
        assert file.get_attribute("accept") == "image/*"
        assert file.get_attribute("capture") is None
        assert errors == []
        browser.close()


def test_the_intro_folds_after_the_first_visit_and_how_it_works_is_a_button(server: Server) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid = server.sign_in()
    with sync_playwright() as p:
        for scheme in ("light", "dark"):
            _intro_round(p, exe, server, sid, scheme)


def _intro_round(p, exe: str | None, server: Server, sid: str, scheme: str) -> None:  # noqa: F811
    server.db.delete_pref("user-1", "scan.intro")
    browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
    ctx = browser.new_context(
        viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True, color_scheme=scheme
    )
    ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))

    def visit() -> None:
        open_page(page, f"{server.base}/scan", idle=False)
        page.wait_for_function("() => window.__scan && window.__scan.showTab")

    visit()
    assert page.locator("#intro").evaluate("e => e.open") is False
    assert page.locator("#scan-first").count() == 1
    assert page.locator("#camera").bounding_box()["y"] < 500
    for _ in range(50):
        if server.db.get_pref("user-1", "scan.intro") == "seen":
            break
        page.wait_for_timeout(100)
    assert server.db.get_pref("user-1", "scan.intro") == "seen"
    visit()
    assert page.locator("#intro").count() == 1 and page.locator("#scan-first").count() == 0
    assert page.locator("#intro").evaluate("e => e.open") is False
    top = page.locator("#camera").bounding_box()["y"]
    assert top < 450, top
    how = page.locator("#how-it-works")
    assert how.evaluate("e => e.tagName") == "A"
    assert _style(how, "textDecorationLine") == "underline"
    assert _style(how, "backgroundColor") in ("rgba(0, 0, 0, 0)", "transparent")
    how.click()
    assert page.locator("#intro").evaluate("e => e.open") is True
    page.locator("#intro button:has-text('Got it')").click()
    assert page.locator("#intro").count() == 0
    for _ in range(50):
        if server.db.get_pref("user-1", "scan.intro") is True:
            break
        page.wait_for_timeout(100)
    visit()
    assert page.locator("#intro").count() == 0
    how.click()
    assert page.locator("#intro").evaluate("e => e.open") is True
    assert errors == [], errors
    browser.close()


@pytest.mark.parametrize("width", [344, 390, 840])
def test_at_200_percent_text_the_hint_leaves_the_name_box_clear(server: Server, width: int) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    with sync_playwright() as p:
        browser, page, errors, _ = _open(p, exe, server, server.sign_in(), width, False, "light")
        page.evaluate(sized("() => { document.documentElement.style.fontSize = '32px'; }"))
        page.evaluate("() => window.__scan.showTab('camera')")
        hint = page.get_by_text(
            "Hold the camera about 15 cm (6 in) from the card, the card in the frame and its name in the "
            "dashed box"
        )
        assert hint.is_visible()
        h, box = hint.bounding_box(), page.locator("#camera .guide .title").bounding_box()
        apart = (
            h["y"] + h["height"] <= box["y"]
            or box["y"] + box["height"] <= h["y"]
            or h["x"] + h["width"] <= box["x"]
            or box["x"] + box["width"] <= h["x"]
        )
        assert apart, (h, box)
        assert h["x"] >= 0 and h["x"] + h["width"] <= width, h
        assert errors == []
        browser.close()


@pytest.mark.parametrize("app", [False, True], ids=["browser", "app"])
def test_type_puts_the_cursor_in_the_name_field(server: Server, app: bool) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    with sync_playwright() as p:
        browser, page, errors, _ = _open(p, exe, server, server.sign_in(), 390, app, "light")
        page.locator(".controls button[title='Type the card name instead']").click()
        page.locator("#type-input").wait_for()
        assert page.evaluate("() => document.activeElement && document.activeElement.id") == "type-input"
        page.locator("[role=tab][data-tab=camera]").click()
        page.locator("#shutter").wait_for()
        page.locator("[role=tab][data-tab=type]").click()
        page.locator("#type-input").wait_for()
        assert page.evaluate("() => document.activeElement && document.activeElement.id") == "type-input"
        reload_page(page, idle=False)
        page.wait_for_function("() => window.__scan && window.__scan.showTab")
        if page.locator("#type-input").count():
            assert page.evaluate("() => document.activeElement && document.activeElement.id") != "type-input"
        assert errors == []
        browser.close()


def test_save_to_binder_offers_undo_that_takes_the_copies_out_again(server: Server) -> None:  # noqa: F811
    from playwright.sync_api import expect, sync_playwright

    exe = _chromium()
    with sync_playwright() as p:
        browser, page, errors, _ = _open(p, exe, server, _link(server), 390, False, "light")
        page.evaluate(ITEMS)
        page.get_by_role("button", name="Save to binder").click()
        note = page.locator("#list-msg .notice.ok")
        expect(note).to_contain_text("Saved 1 card (2 copies) to your binder", timeout=10_000)
        rows = server.ark.collections.get("alice", {})
        assert len(rows) == 1 and next(iter(rows.values()))["quantity"] == 2, rows
        undo = note.get_by_role("button", name="Undo")
        assert undo.count() == 1
        undo.click()
        expect(page.locator("#list-msg .notice.ok")).to_contain_text(
            "Taken out of your binder again", timeout=10_000
        )
        assert server.ark.collections.get("alice", {}) == {}
        assert errors == []
        browser.close()


CARD_2 = CARD.replace("Sol Ring", "Arcane Signet").replace("sol-ring", "arcane-signet").replace("472", "331")
TWO_ITEMS = (
    "() => { const s = window.__scan; s.state.items = ["
    "  {quantity: 2, name: 'Sol Ring', status: 'exact', note: '', card: " + CARD + "},"
    "  {quantity: 1, name: 'Arcane Signet', status: 'exact', note: '', card: " + CARD_2 + "}];"
    " s.showTab('list'); }"
)


def test_a_failed_undo_retries_only_the_rows_still_in_the_binder(server: Server) -> None:  # noqa: F811
    from playwright.sync_api import expect, sync_playwright

    exe = _chromium()
    calls: list[str] = []
    with sync_playwright() as p:
        browser, page, errors, _ = _open(p, exe, server, _link(server), 390, False, "light")
        page.evaluate(TWO_ITEMS)
        page.get_by_role("button", name="Save to binder").click()
        note = page.locator("#list-msg .notice.ok")
        expect(note).to_contain_text("Saved 2 cards (3 copies) to your binder", timeout=10_000)
        rows = server.ark.collections.get("alice", {})
        assert len(rows) == 2, rows
        signet = next(rid for rid, r in rows.items() if r["card"]["oracleCard"]["name"] == "Arcane Signet")
        failures = {"left": 1}

        def on_rows(route):
            calls.append(route.request.method + " " + route.request.url.split("/rows/")[1].split("?")[0])
            if route.request.url.split("/rows/")[1].split("?")[0] == str(signet) and failures["left"]:
                failures["left"] -= 1
                route.fulfill(
                    status=503,
                    content_type="application/json",
                    body='{"ok": false, "error": "busy", "message": "Archidekt is busy"}',
                )
                return
            route.continue_()

        page.route(re.compile(r"/collection/api/rows/"), on_rows)
        undo = page.locator("#list-msg").get_by_role("button", name="Undo")
        undo.click()
        expect(page.locator("#list-msg .notice.error")).to_contain_text(
            "Took 2 of 3 copies out of your binder; the rest could not be taken out", timeout=10_000
        )
        words = page.locator("#list-msg .notice.error").evaluate(
            "e => [...e.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join('').trim()"
        )
        assert words == (
            "Took 2 of 3 copies out of your binder; the rest could not be taken out: Archidekt is busy. "
            "Press Undo again for the rest."
        ), words
        assert len(server.ark.collections.get("alice", {})) == 1
        assert undo.count() == 1 and undo.is_enabled() and undo.is_visible()
        undo.click()
        expect(page.locator("#list-msg .notice.ok")).to_contain_text(
            "Taken out of your binder again", timeout=10_000
        )
        assert server.ark.collections.get("alice", {}) == {}
        assert len(calls) == 3 and calls[2].endswith(str(signet)) and calls.count(calls[2]) == 2, calls
        assert errors == []
        browser.close()


INTRO_OVERLAPS = """() => {
  const sel = '#intro summary, #intro summary h2, #intro .list-actions button, #how-it-works,'
    + ' .hubseg.tabs button';
  const els = [...document.querySelectorAll(sel)].filter(e => e.getClientRects().length);
  const out = [];
  for (let i = 0; i < els.length; i++) for (let j = i + 1; j < els.length; j++) {
    if (els[i].contains(els[j]) || els[j].contains(els[i])) continue;
    const a = els[i].getBoundingClientRect(), b = els[j].getBoundingClientRect();
    const w = Math.min(a.right, b.right) - Math.max(a.left, b.left);
    const h = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
    if (w > 0 && h > 0) {
      out.push([els[i].textContent.trim(), els[j].textContent.trim(), Math.round(w), Math.round(h)]);
    }
  }
  return out;
}"""


@pytest.mark.parametrize("zoom", ["none", "text"])
@pytest.mark.parametrize("width", [360, 412])
def test_the_folded_intro_has_no_boxes_and_got_it_never_meets_how_it_works(
    server: Server,  # noqa: F811
    width: int,
    zoom: str,
) -> None:
    from playwright.sync_api import sync_playwright

    from .test_text_zoom_browser import TEXT_200

    exe = _chromium()
    with sync_playwright() as p:
        browser, page, errors, _ = _open(p, exe, server, server.sign_in(), width, False, "light")
        if zoom == "text":
            page.evaluate(TEXT_200)
            redrawn(page)
        page.locator("#how-it-works").click()
        got_it = page.locator("#intro .list-actions button", has_text="Got it")
        assert page.locator("#intro").evaluate("e => e.open") is True
        box = got_it.bounding_box()
        assert box and box["height"] >= 44, box
        assert box["x"] >= 0 and box["x"] + box["width"] <= width, box
        assert page.evaluate(INTRO_OVERLAPS) == []
        assert page.evaluate("() => document.documentElement.scrollWidth") <= width
        page.locator("#intro summary").click()
        assert page.locator("#intro").evaluate("e => e.open") is False
        assert got_it.evaluate("e => e.getClientRects().length") == 0
        assert got_it.evaluate("e => e.checkVisibility()") is False
        assert page.evaluate(INTRO_OVERLAPS) == [], (width, zoom)
        assert page.evaluate("() => document.documentElement.scrollWidth") <= width
        page.locator("#intro summary").click()
        assert got_it.bounding_box()["height"] >= 44 and page.evaluate(INTRO_OVERLAPS) == []
        assert errors == []
        browser.close()


TAB_RECTS = """() => {
  const seg = document.querySelector('.scan .tabs');
  const rd = (r) => ({l: r.left, r: r.right, t: r.top, b: r.bottom, w: r.width, h: r.height});
  const tabs = [...seg.querySelectorAll('[role=tab]')].map((b) => {
    const text = [...b.childNodes].find((n) => n.nodeType === 3 && n.textContent.trim());
    const rg = document.createRange(); rg.selectNodeContents(text);
    const badge = b.querySelector('.badge');
    return {name: text.textContent.trim(), box: rd(b.getBoundingClientRect()),
            words: rd(rg.getBoundingClientRect()), lines: rg.getClientRects().length,
            badge: badge ? rd(badge.getBoundingClientRect()) : null,
            chosen: b.getAttribute('aria-selected') === 'true'};
  });
  return {tabs, seg: rd(seg.getBoundingClientRect()), over: seg.scrollWidth > seg.clientWidth + 1,
          start: seg.classList.contains('more-start'), end: seg.classList.contains('more-end'),
          page: document.documentElement.scrollWidth};
}"""


def _inside(inner: dict, outer: dict) -> bool:
    return inner["l"] >= outer["l"] - 1 and inner["r"] <= outer["r"] + 1


def _apart(a: dict, b: dict) -> bool:
    gap = 0.5
    sideways = a["r"] <= b["l"] + gap or b["r"] <= a["l"] + gap
    return sideways or a["b"] <= b["t"] + gap or b["b"] <= a["t"] + gap


@pytest.mark.parametrize("zoom", ["none", "root"])
@pytest.mark.parametrize("width", [360, 412])
def test_the_tabs_keep_their_names_whole_and_apart_at_200_percent_text(
    server: Server,  # noqa: F811
    width: int,
    zoom: str,
) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    with sync_playwright() as p:
        browser, page, errors, _ = _open(p, exe, server, server.sign_in(), width, False, "light")
        if zoom == "root":
            page.evaluate(sized("() => { document.documentElement.style.fontSize = '200%'; }"))
            redrawn(page)
        got = page.evaluate(TAB_RECTS)
        tabs = got["tabs"]
        assert [t["name"] for t in tabs] == ["Camera", "Type", "List", "Sessions"]
        for t in tabs:
            assert t["box"]["w"] >= 44 and t["box"]["h"] >= 44, t
            assert t["lines"] == 1 and _inside(t["words"], t["box"]), t
            if t["badge"]:
                assert _inside(t["badge"], t["box"]) and _apart(t["badge"], t["words"]), t
        for i, a in enumerate(tabs):
            for j, b in enumerate(tabs):
                if i != j:
                    assert _apart(a["words"], b["box"]), (a, b)
                    if a["badge"]:
                        assert _apart(a["badge"], b["box"]), (a, b)
        assert got["page"] <= width, got
        if got["over"]:
            assert got["start"] or got["end"], got
            chosen = next(t for t in tabs if t["chosen"])
            assert _inside(chosen["box"], got["seg"]), (chosen, got["seg"])
        else:
            assert not got["start"] and not got["end"], got
        assert errors == []
        browser.close()
