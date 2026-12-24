from __future__ import annotations

from pathlib import Path

import pytest

from .kept_browser import borrowed, one_browser  # noqa: F401
from .test_alerts_center_browser import _alerts, _exe
from .test_settings_page_browser import _admin
from .test_suggest_browser import Server, server  # noqa: F401
from .waits import open_page, settled

pytest.importorskip("playwright")

NO_SESSION_STORAGE = (
    "Object.defineProperty(window, 'sessionStorage',"
    " { get() { throw new DOMException('off', 'SecurityError'); } });"
)


def _signed_in(p, exe, server: Server, width: int = 1280):  # noqa: F811
    browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
    ctx = browser.new_context(viewport={"width": width, "height": 860})
    ctx.add_cookies([{"name": "mtg_session", "value": server.sign_in(), "url": server.base}])
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    return browser, page, errors


def test_the_space_bar_opens_a_rows_details_like_the_button_it_looks_like(tmp_path: Path) -> None:
    from playwright.sync_api import expect

    admin = Server(tmp_path, admin_group="mtg-admins")
    admin.start()
    exe = _exe()
    try:
        with borrowed() as p:
            browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
            ctx = browser.new_context(viewport={"width": 1280, "height": 860})
            ctx.add_cookies([{"name": "mtg_session", "value": _admin(admin), "url": admin.base}])
            page = ctx.new_page()
            admin.db.audit("member_data_deleted", sub="user-1", detail={"rows": 1})
            open_page(page, f"{admin.base}/admin/activity", idle=False)
            more = page.locator(".act-table .c-more").first
            more.focus()
            page.keyboard.press("Space")
            expect(more).to_have_attribute("aria-expanded", "true")
            expect(page.locator(".act-table .more-body").first).to_be_visible()
            assert page.url == f"{admin.base}/admin/activity"
            browser.close()
    finally:
        admin.stop()


def test_the_bell_count_is_asked_only_once_the_page_has_loaded(server: Server) -> None:  # noqa: F811

    exe = _exe()
    with borrowed() as p:
        browser, page, errors = _signed_in(p, exe, server)
        order: list[str] = []
        held: list = []

        def with_slow_picture(route) -> None:
            resp = route.fetch()
            route.fulfill(response=resp, body=resp.text().replace("</main>", "<img src='/slow.png'></main>"))

        def count(route) -> None:
            order.append("count asked")
            route.continue_()

        page.route(f"{server.base}/decks", with_slow_picture)
        page.route("**/slow.png", lambda route: held.append(route))
        page.route("**/notifications/count", count)
        with page.expect_request("**/slow.png"):
            page.goto(f"{server.base}/decks", wait_until="commit")
        page.wait_for_function("() => window.MtgBell")
        order.append("page still loading")
        with page.expect_request("**/notifications/count"):
            held[0].fulfill(status=404)
        page.evaluate("() => 0")
        assert order == ["page still loading", "count asked"] and errors == []
        browser.close()


def test_opening_the_bell_clears_its_count_and_the_next_page_asks_again(server: Server) -> None:  # noqa: F811
    from playwright.sync_api import expect

    exe = _exe()
    with borrowed() as p:
        browser, page, errors = _signed_in(p, exe, server)
        _alerts(server)
        open_page(page, f"{server.base}/decks", idle=False)
        bell = page.locator("[data-bell]:visible").first
        expect(bell).to_have_attribute("aria-label", "Alerts, 3 new")
        bell.click()
        page.locator(".mtgbox.al-box .al-row").first.wait_for()
        settled(page)
        expect(bell).to_have_attribute("aria-label", "Alerts")
        _alerts(server, 1)
        open_page(page, f"{server.base}/decks", idle=False)
        expect(page.locator("[data-bell]:visible").first).to_have_attribute("aria-label", "Alerts, 1 new")
        assert errors == []
        browser.close()


def test_the_bell_still_counts_lists_and_acts_with_storage_off(server: Server) -> None:  # noqa: F811
    from playwright.sync_api import expect

    exe = _exe()
    with borrowed() as p:
        browser, page, errors = _signed_in(p, exe, server)
        _alerts(server)
        page.add_init_script(NO_SESSION_STORAGE)
        open_page(page, f"{server.base}/decks", idle=False)
        bell = page.locator("[data-bell]:visible").first
        expect(bell).to_have_attribute("aria-label", "Alerts, 3 new")
        bell.click()
        box = page.locator(".mtgbox.al-box")
        expect(box.locator(".al-row")).to_have_count(3)
        box.locator("[data-al-all='read_all']").click()
        expect(box.get_by_role("button", name="Undo")).to_be_visible()
        assert errors == []
        browser.close()


def test_an_alert_action_that_is_signed_out_or_offline_says_so_in_the_shared_words(
    server: Server,  # noqa: F811
) -> None:
    from playwright.sync_api import expect

    exe = _exe()
    with borrowed() as p:
        browser, page, errors = _signed_in(p, exe, server)
        _alerts(server)
        open_page(page, f"{server.base}/decks", idle=False)
        page.locator("[data-bell]:visible").first.click()
        page.locator(".mtgbox.al-box .al-row").first.wait_for()
        settled(page)
        read_all = page.locator(".mtgbox [data-al-all='read_all']")
        toast = page.locator(".toast.cards-toast.error")
        page.route("**/notifications/act", lambda route: route.abort())
        read_all.click()
        expect(toast.locator(".msg")).to_have_text(page.evaluate("() => window.MtgFetch.NO_CONNECTION"))
        page.route("**/notifications/act", lambda route: route.fulfill(status=401, json={"ok": False}))
        read_all.click()
        expect(toast.locator(".msg")).to_have_text(page.evaluate("() => window.MtgFetch.SIGNED_OUT"))
        expect(toast.get_by_role("link", name="Sign in")).to_be_attached()
        assert errors == []
        browser.close()


LINES = """() => {
  const t = document.querySelector('.cards-toast');
  const icon = t.querySelector('svg.ok').getBoundingClientRect();
  const words = [...t.querySelectorAll('.msg')].pop();
  const range = document.createRange();
  range.selectNodeContents([...words.childNodes].find(n => n.nodeType === 3));
  const first = range.getClientRects()[0];
  return { middle: (icon.top + icon.bottom) / 2, top: first.top, bottom: first.bottom };
}"""


def test_at_200_percent_text_the_toasts_check_mark_stays_on_the_messages_first_line(
    server: Server,  # noqa: F811
) -> None:

    exe = _exe()
    with borrowed() as p:
        browser, page, errors = _signed_in(p, exe, server, 360)
        open_page(page, f"{server.base}/decks", idle=False)
        page.add_style_tag(content="html{font-size:200%}")
        page.evaluate(
            "() => window.MtgMenu.toast('Swiftfoot Boots is now on your watchlist.',"
            " { ok: true, actions: [Object.assign(document.createElement('button'),"
            " { className: 'btn', textContent: 'Undo' })] })"
        )
        at = page.evaluate(LINES)
        assert at["top"] <= at["middle"] <= at["bottom"], at
        assert errors == []
        browser.close()


def test_a_new_toast_is_lifted_above_the_one_already_showing(server: Server) -> None:  # noqa: F811

    exe = _exe()
    with borrowed() as p:
        browser, page, errors = _signed_in(p, exe, server, 390)
        open_page(page, f"{server.base}/decks", idle=False)
        page.evaluate(
            "() => { const t = document.createElement('div'); t.className = 'toast deck-toast first';"
            " t.textContent = 'Saving Sol Ring'; document.body.appendChild(t);"
            " window.MtgMenu.toast('Name copied.', { ok: true }); }"
        )
        settled(page)
        old = page.locator(".toast.first").bounding_box()
        new = page.locator(".toast.cards-toast").bounding_box()
        assert new["y"] + new["height"] <= old["y"], (new, old)
        assert errors == []
        browser.close()
