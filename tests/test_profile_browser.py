from __future__ import annotations

import io
import re

import pytest

from .test_card_search_filters_browser import CONTRAST
from .test_cardsearch_browser import _chromium, _page
from .test_editor_browser import _link
from .test_overflow_sweep_browser import MEASURE
from .test_suggest_browser import Server
from .test_text_zoom_browser import ROOT_200, TEXT_200
from .waits import bell_read, expect, form_aged, open_page, resize, settled

MAIN_BUTTON = ".acts button:is(.primary, .danger, .btn-primary, .btn-danger)"
TEXT = (
    ".acc h2, .acc .ui-row .lab, .acc .ui-row .help, .acc .ui-row label, .acc .btn, .acc button, "
    ".acc #archidekt-only p, .acc .muted, .acc .notice, .col-vis .t, .col-vis .btn, .col-vis button, "
    ".mtgbox h2, .mtgbox p, .mtgbox .acts button, .al-title, .al-text, .al-meta, .bell-badge, .hq .wdg .lab, "
    ".hq .wdg .big, .hq .wdg .det"
)
NOTES = [
    {
        "notificationType": "ForumThread",
        "text": "bob_brews replied to your thread",
        "selfId": 77,
        "seen": False,
    },
    {
        "notificationType": "DeckThread",
        "text": "carol_c commented on “Meren Graveyard Value”",
        "linkId": 42,
        "seen": False,
    },
    {"notificationType": "Contest", "text": "Your entry was reviewed", "linkId": 12, "seen": False},
    {"notificationType": "Profile", "text": "dave started following you", "linkId": "dave", "seen": True},
]


def _png(fmt: str = "PNG", size: tuple[int, int] = (64, 64)) -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", size, (10, 120, 200)).save(out, format=fmt)
    return out.getvalue()


@pytest.fixture
def server(tmp_path):
    from mtg_gateway import profile_page

    for d in (profile_page._PROFILE, profile_page._COUNT, profile_page._LIST, profile_page._LAST_ERROR):
        d.clear()
    s = Server(tmp_path)
    s.ark.account.notes["alice"] = [dict(n) for n in NOTES]
    object.__setattr__(s.app.state.gateway.settings, "writes_enabled", True)
    s.start()
    try:
        yield s
    finally:
        s.stop()


def _targets(page, sel: str) -> list[float]:
    return page.evaluate(
        "(sel) => [...document.querySelectorAll(sel)].filter(b => b.offsetParent !== null)"
        ".map(b => Math.min(b.getBoundingClientRect().width, b.getBoundingClientRect().height))",
        sel,
    )


@pytest.mark.parametrize(
    "width,theme", [(344, "light"), (390, "dark"), (810, "light"), (1366, "dark"), (1366, "light")]
)
def test_the_screens_fit_every_width_in_both_themes(server: Server, width: int, theme: str) -> None:
    from playwright.sync_api import sync_playwright

    sid = _link(server)
    exe = _chromium()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, theme, exe)
        open_page(page, f"{server.base}/account/details/profile")
        rail = page.evaluate(
            "() => getComputedStyle(document.querySelector('.tabbar')).flexDirection === 'column'"
        )
        bell = page.locator(".tabbar a.bell" if rail else ".topbar .bell")
        badge = bell.locator(".n")
        badge.wait_for(state="visible", timeout=4000)
        assert badge.inner_text() == "3" and bell.get_attribute("aria-label") == "Alerts, 3 new"
        for path in (
            "/account",
            "/account/details",
            "/account/details/archidekt",
            "/account/details/profile",
            "/account/details/email",
            "/account/details/defaults",
            "/collection",
            "/",
            "/notifications",
        ):
            open_page(page, f"{server.base}{path}")
            assert page.evaluate(MEASURE) == [], path
            assert page.evaluate(CONTRAST, TEXT) == [], path
            if width < 900:
                sizes = _targets(
                    page,
                    ".acc .ui-row .switch, .acc .ui-row .msel-btn, .acc .btn, .acc button:not(.inline), "
                    ".col-vis .btn, .col-vis button, .topbar .bell, .tabbar a.bell, .al-main, "
                    ".hq .wdg .go .btn, .yhub .yrow, .yhub details.yrow > summary, .yhub .ysignout button",
                )
                assert sizes and min(sizes) >= 43.5, (path, sizes)
        open_page(page, f"{server.base}/account/details/profile")
        page.locator("[data-box-open='picture']").click()
        box = page.locator("#picture")
        box.wait_for(state="visible")
        assert "Choose a JPEG or PNG up to 1 MB." in box.inner_text()
        use = page.locator("#pr-use")
        assert use.is_disabled()
        page.locator("#pr-file").set_input_files(
            {"name": "me.gif", "mimeType": "image/gif", "buffer": _png("GIF")}
        )
        expect(page.locator("#pr-err")).to_contain_text("Use a JPEG or PNG picture.")
        assert use.is_disabled() and "Use a JPEG or PNG picture." in page.locator("#pr-err").inner_text()
        page.locator("#pr-file").set_input_files(
            {"name": "me.png", "mimeType": "image/png", "buffer": _png()}
        )
        expect(page.locator("#pr-preview img")).to_have_count(1)
        expect(use).to_be_enabled()
        settled(page)
        assert use.is_enabled() and page.locator("#pr-preview img").count() == 1
        assert "me.png" in page.locator("#pr-filename").inner_text()
        assert page.evaluate(MEASURE) == []
        assert page.evaluate(CONTRAST, TEXT) == []
        use.click()
        page.wait_for_url("**/account/details/profile?ok=picture*")
        assert "Picture saved on Archidekt and read back." in page.locator("#profile").inner_text()
        assert server.ark.account.uploads and server.ark.account.uploads[-1][0] == "alice"
        browser.close()
    assert errors == []


def test_switches_and_drop_downs_save_in_place_and_the_bell_opens_its_box(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    sid = _link(server)
    exe = _chromium()
    me = server.ark.account.profile("alice")
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 390, "light", exe)
        open_page(page, f"{server.base}/account/details/email")
        form_aged(page)
        page.locator("label[class='switch']:has(#pr-newsletter)").click()
        page.locator(".toast").wait_for(state="visible", timeout=4000)
        assert "Saved on Archidekt." in page.locator(".toast").inner_text()
        assert me["profile"]["newsletterable"] is True
        with page.expect_response(lambda r: r.request.method == "POST" and r.url.startswith(server.base)):
            page.locator("label[class='switch']:has(#pr-site_notifications)").click()
        assert me["accountSettings"]["noArchidektNotifications"] is True
        open_page(page, f"{server.base}/account/details/defaults")
        form_aged(page)
        with page.expect_response(lambda r: r.request.method == "POST" and r.url.startswith(server.base)):
            page.select_option("#pr-deck_view", "grid")
        assert me["accountSettings"]["deckView"] == 2
        page.evaluate(
            "() => { document.querySelector('#pr-search_game')"
            ".insertAdjacentHTML('beforeend', \"<option value='moon'>Moon</option>\"); }"
        )
        page.select_option("#pr-search_game", "moon")
        expect(page.locator(".toast.error")).to_contain_text("takes one of")
        expect(page.locator("#pr-search_game")).to_have_value("paper")
        assert "takes one of" in page.locator(".toast.error").inner_text()
        assert page.locator("#pr-search_game").input_value() == "paper"
        open_page(page, f"{server.base}/account/details/profile")
        form_aged(page)
        page.fill("#pr-bio", "Commander player in Leeds.")
        page.locator("#pr-f button").click()
        page.wait_for_url("**/account/details/profile?ok=profile*")
        assert "Profile saved on Archidekt: bio. Read back." in page.locator("#profile").inner_text()
        badge = page.locator(".topbar .bell .n")
        badge.wait_for(state="visible", timeout=4000)
        assert badge.inner_text() == "3"
        page.locator(".topbar .bell").click()
        box = page.locator(".mtgbox-scrim .mtgbox")
        box.wait_for(state="visible")
        page.locator(".mtgbox .al-list").wait_for(state="visible", timeout=4000)
        rows = page.locator(".mtgbox .al-row")
        assert rows.count() == 4 and page.locator(".mtgbox .al-row.unread").count() == 3
        assert page.locator(".bell-badge").inner_text() == "3 unread"
        assert "Deck comment" in box.inner_text()
        assert box.locator("[data-al-all='read_all']").is_enabled()
        assert box.locator("[data-al-all='clear_all']").is_enabled()
        assert page.evaluate(MEASURE) == []
        assert page.evaluate(CONTRAST, TEXT) == []
        targets = ".mtgbox .al-main, .mtgbox .al-kebab, .mtgbox [data-al-all], .mtgbox .acts .btn"
        assert min(_targets(page, targets)) >= 43.5
        page.keyboard.press("Escape")
        page.locator(".mtgbox-scrim").wait_for(state="detached")
        assert not badge.is_visible()
        open_page(page, f"{server.base}/")
        bell_read(page)
        assert page.locator("[data-bell-row]").is_hidden()
        page.evaluate(
            "() => sessionStorage.setItem(MtgMenu.memberKey('mtg-bell'),"
            " JSON.stringify({at: Date.now(), n: 1}))"
        )
        resize(page, {"width": 1366, "height": 860})
        open_page(page, f"{server.base}/")
        page.locator("[data-bell-row]").wait_for(state="visible", timeout=4000)
        assert page.locator("[data-bell-row] .what").inner_text() == "1 new alert"
        page.locator("[data-bell-open]").click()
        page.locator(".mtgbox .al-list").wait_for(state="visible", timeout=4000)
        page.keyboard.press("Escape")
        browser.close()
    assert errors == []


def test_make_it_public_asks_once_more_and_private_is_one_press(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    sid = _link(server)
    exe = _chromium()
    me = server.ark.account.profile("alice")
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1366, "light", exe)
        open_page(page, f"{server.base}/collection")
        form_aged(page)
        vis = page.locator("#visibility")
        assert re.search(r"Private\s*only you can see it", vis.inner_text())
        page.locator("[data-box-open='col-vis']").click()
        box = page.locator("#col-vis")
        box.wait_for(state="visible")
        assert "Make your binder public?" in box.inner_text()
        final = box.locator(MAIN_BUTTON).last
        assert final.inner_text().strip() == "Make it public" and "primary" in (
            final.get_attribute("class") or ""
        )
        box.locator(".acts button", has_text="Keep it private").click()
        page.locator(".mtgbox-scrim").wait_for(state="detached")
        assert me["profile"]["is_collection_public"] is False
        page.locator("[data-box-open='col-vis']").click()
        box.wait_for(state="visible")
        final.click()
        page.wait_for_url("**/collection?ok=public*")
        form_aged(page)
        assert me["profile"]["is_collection_public"] is True
        vis = page.locator("#visibility")
        assert re.search(r"Public\s*anyone can see it on your Archidekt profile", vis.inner_text())
        assert "Your binder is public on Archidekt." in vis.inner_text()
        vis.locator("button", has_text="Make it private").click()
        page.wait_for_url("**/collection?ok=private*")
        assert me["profile"]["is_collection_public"] is False
        browser.close()
    assert errors == []


@pytest.mark.parametrize("zoom", ["root", "text"])
def test_account_holds_together_on_a_phone_at_200_percent_text(server: Server, zoom: str) -> None:
    from playwright.sync_api import sync_playwright

    sid = _link(server)
    exe = _chromium()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 390, "light", exe)
        for path in (
            "/account",
            "/account/details",
            "/account/details/archidekt",
            "/account/details/email",
            "/account/details/defaults",
            "/collection",
            "/notifications",
        ):
            open_page(page, f"{server.base}{path}")
            page.evaluate(ROOT_200 if zoom == "root" else TEXT_200)
            settled(page)
            assert page.evaluate(MEASURE) == [], (path, zoom)
        open_page(page, f"{server.base}/account/details/profile")
        page.evaluate(ROOT_200 if zoom == "root" else TEXT_200)
        page.locator("[data-box-open='picture']").click()
        page.locator("#picture").wait_for(state="visible")
        assert page.evaluate(MEASURE) == [], zoom
        browser.close()
    assert errors == []
