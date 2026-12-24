from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from .kept_browser import borrowed, one_browser  # noqa: F401
from .test_cardsearch_browser import _chromium
from .test_scan_layout_browser import ITEMS, _open
from .test_suggest_browser import Server, server  # noqa: F401

pytest.importorskip("playwright")

SW = Path(__file__).resolve().parents[1] / "src" / "mtg_gateway" / "scan" / "static" / "sw.js"

AFTER_JSON = (
    "() => { const read = Response.prototype.json; window.__answers = 0;"
    " Response.prototype.json = function () { return read.call(this).then((d) => {"
    " setTimeout(() => { window.__answers += 1; }, 0); return d; }); }; }"
)

SW_HARNESS = r"""
const fs = require("fs");
const [path, raw] = process.argv.slice(2);
const listeners = {}, kept = [];
const self = { location: new URL("https://gw.test/scan/sw.js?v=1"),
  addEventListener: (n, f) => { listeners[n] = f; }, skipWaiting() {}, clients: { claim() {} } };
const caches = { open: async () => ({ match: async () => undefined, put: (req) => kept.push(req.url) }),
  keys: async () => [], delete: async () => true };
const fetch = async () => ({ ok: true, clone() { return this; } });
new Function("self", "caches", "fetch", fs.readFileSync(path, "utf8"))(self, caches, fetch);
(async () => {
  const answered = [];
  for (const u of JSON.parse(raw)) {
    listeners.fetch({ request: { url: "https://gw.test" + u, method: "GET" },
      respondWith: (p) => answered.push(p.then(() => u)) });
  }
  console.log(JSON.stringify({ taken: await Promise.all(answered), kept }));
})();
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is needed to run sw.js")
def test_the_service_worker_takes_and_keeps_only_static_assets_never_a_signed_in_answer(
    tmp_path: Path,
) -> None:
    harness = tmp_path / "sw_harness.js"
    harness.write_text(SW_HARNESS, encoding="utf-8")
    static = ["/scan/static/scan.js?v=1", "/scan/static/vendor/ocr.wasm"]
    signed_in = ["/scan?v=1", "/scan/api/sessions?v=1", "/collection?v=2", "/api/v1/decks?v=1"]
    out = subprocess.run(
        ["node", str(harness), str(SW), json.dumps(signed_in + static)],
        capture_output=True,
        text=True,
        check=True,
    )
    got = json.loads(out.stdout)
    assert got["taken"] == static
    assert got["kept"] == ["https://gw.test" + u for u in static]


def test_the_menus_own_step_back_does_not_close_the_menu_opened_right_after(
    server: Server,  # noqa: F811
) -> None:
    from playwright.sync_api import expect

    exe = _chromium()
    with borrowed() as p:
        browser, page, errors, _ = _open(p, exe, server, server.sign_in(), 390, False, "dark")
        page.evaluate(ITEMS)
        page.locator("ul.items > li").first.locator(".kebab").click()
        expect(page.locator(".ctxmenu.scan-menu")).to_have_count(1)
        page.evaluate(
            """() => new Promise((done) => {
                 addEventListener('popstate', () => done(), { once: true });
                 document.querySelector('.ctxmenu.scan-menu').dispatchEvent(
                   new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
                 document.querySelectorAll('ul.items > li .kebab')[1].click();
               })"""
        )
        expect(page.locator(".ctxmenu.scan-menu .head")).to_have_text("Cultivate")
        assert errors == []
        browser.close()


def test_a_scroll_as_the_menu_opens_does_not_close_it_and_a_later_one_does(
    server: Server,  # noqa: F811
) -> None:
    from playwright.sync_api import expect

    exe = _chromium()
    with borrowed() as p:
        browser, page, errors, _ = _open(p, exe, server, server.sign_in(), 1280, False, "light")
        page.evaluate(ITEMS)
        menu = page.locator(".ctxmenu.scan-menu")
        page.evaluate(
            """() => { document.querySelector('ul.items > li .kebab').click();
                 document.dispatchEvent(new Event('scroll')); }"""
        )
        expect(menu).to_have_count(1)
        page.evaluate(
            """() => { const now = Date.now; Date.now = () => now() + 1000;
                 document.dispatchEvent(new Event('scroll')); Date.now = now; }"""
        )
        expect(menu).to_have_count(0)
        assert errors == []
        browser.close()


def test_undo_after_remove_puts_the_row_back_where_it_was(server: Server) -> None:  # noqa: F811
    from playwright.sync_api import expect

    exe = _chromium()
    with borrowed() as p:
        browser, page, errors, _ = _open(p, exe, server, server.sign_in(), 1280, False, "light")
        page.evaluate(ITEMS)
        rows = page.locator("ul.items > li")
        rows.first.locator(".kebab").click()
        page.locator(".ctxmenu.scan-menu").get_by_role("menuitem", name="Remove").click()
        expect(rows).to_have_count(1)
        page.locator(".toast.cards-toast button", has_text="Undo").click()
        expect(rows).to_have_count(2)
        assert rows.evaluate_all("els => els.map(e => e.dataset.name)") == ["Sol Ring", "Cultivate"]
        assert errors == []
        browser.close()


def test_a_saved_scan_changed_since_is_saved_again_before_a_deck_page_reads_it(
    server: Server,  # noqa: F811
) -> None:
    from playwright.sync_api import expect

    exe = _chromium()
    with borrowed() as p:
        browser, page, errors, _ = _open(p, exe, server, server.sign_in(), 1280, False, "light")
        page.evaluate(ITEMS)
        page.get_by_role("button", name="Save scan").click()
        expect(page.locator("#list-msg .notice.ok")).to_be_visible()
        page.locator("ul.items > li").first.locator("button.plus").click()
        expect(page.locator("#summary")).to_contain_text("unsaved changes")
        page.get_by_role("button", name="New deck from these cards").click()
        page.wait_for_url("**/decks/new?scan_session=*")
        sid = page.url.split("scan_session=")[1]
        stored = page.context.request.get(f"{server.base}/scan/api/sessions/{sid}").json()
        assert [i["quantity"] for i in stored["items"]] == [3, 1], stored
        assert errors == []
        browser.close()


def test_saved_scans_that_arrive_after_another_tab_was_opened_do_not_take_the_panel(
    server: Server,  # noqa: F811
) -> None:
    from playwright.sync_api import expect

    exe = _chromium()
    with borrowed() as p:
        browser, page, errors, _ = _open(p, exe, server, server.sign_in(), 1280, False, "light")
        page.evaluate(ITEMS)
        held: list = []
        page.route("**/scan/api/sessions", lambda route: held.append(route))
        with page.expect_request("**/scan/api/sessions"):
            page.evaluate("() => window.__scan.showTab('sessions')")
        page.evaluate("() => window.__scan.showTab('list')")
        page.evaluate(AFTER_JSON)
        held[0].fulfill(json={"ok": True, "sessions": []})
        page.wait_for_function("() => window.__answers > 0")
        expect(page.locator("ul.items > li")).to_have_count(2)
        assert "No saved scans yet." not in page.locator("#panel").inner_text()
        assert errors == []
        browser.close()
