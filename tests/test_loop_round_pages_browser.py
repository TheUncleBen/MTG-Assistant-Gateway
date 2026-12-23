"""The 0.7.48 loop round's page fixes in headless Chromium (docs/UI-STANDARD.md), on the overflow
sweep's data: the Alerts actions are one row on a phone and only the ones that can act, the
Binder's picked view has no hole under its title, Home's title keeps its size on a phone, the Scan
page keeps the camera on a phone's first screen with chips that hug their words, a folder's trail
is one row over its heading, a Watchlist row's main action is its 44 px chevron, a form's main
action takes a phone's row, a report's title is one line, and the admin Settings chips share the
form's column. Skipped without a Chromium build."""

# ruff: noqa: E501 - the scripts the browser runs are kept one statement a line
from __future__ import annotations

import pytest

from .test_cardsearch_browser import _page
from .test_overflow_sweep_browser import LONGUSER, _seed, server  # noqa: F401
from .test_scan_browser import _chromium_path
from .test_suggest_browser import Server
from .waits import open_page

pytest.importorskip("playwright")

SHOWN = """(sel) => [...document.querySelectorAll(sel)].filter(e => e.getClientRects().length).map(e => {
  const r = e.getBoundingClientRect();
  return {text: e.innerText.trim(), left: Math.round(r.left), right: Math.round(r.right),
          top: Math.round(r.top), bottom: Math.round(r.bottom), width: Math.round(r.width),
          height: Math.round(r.height)}; })"""


def _start(server: Server) -> tuple[str, str, str]:  # noqa: F811
    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid, pending = _seed(server)
    server.app.state.gateway.decks.archidekt_budget.per_window = 100_000
    return sid, pending, exe


@pytest.mark.parametrize("width", [320, 360, 412])
def test_alerts_actions_are_one_row_on_a_phone(server: Server, width: int) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    sid, _pending, exe = _start(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, "light", exe)
        # nothing kept: only Settings is drawn, at its own width, on the title's row at its end as a
        # top app bar's trailing action (C4 of the 0.7.48 round 2), the purpose line under both
        open_page(page, f"{server.base}/notifications")
        acts = page.evaluate(SHOWN, ".al-acts button, .al-acts a")
        (h1,) = page.evaluate(SHOWN, "main h1")
        assert [a["text"] for a in acts] == ["Settings"], acts
        (sub,) = page.evaluate(SHOWN, "main .al-head > .ui-sub")
        assert acts[0]["top"] < h1["bottom"] and acts[0]["bottom"] > h1["top"], (h1, acts)
        assert h1["bottom"] - 1 <= sub["top"] and acts[0]["bottom"] <= sub["top"] + 1, (h1, sub, acts)
        assert acts[0]["width"] < width / 2 and acts[0]["right"] > width - 24, acts
        # with alerts to mark and clear: three whole buttons on one row, in a phone's short words
        for i in range(2):
            server.db.add_gateway_alert("user-1", "applied", f"Applied · Deck {i}", "Done.", "/history")
        open_page(page, f"{server.base}/notifications")
        acts = page.evaluate(SHOWN, ".al-acts button, .al-acts a")
        assert [a["text"] for a in acts] == ["Read all", "Clear all", "Settings"], acts
        # each button's name is the words on it (voice control: "press Read all")
        for words in ("Read all", "Clear all"):
            assert page.get_by_role("button", name=words, exact=True).count() == 1, words
        assert page.get_by_role("button", name="Mark all read").count() == 0
        # the purpose line comes right under the title, before the actions
        (sub,) = page.evaluate(SHOWN, "main .al-head > .ui-sub")
        (h1,) = page.evaluate(SHOWN, "main h1")
        assert h1["bottom"] - 1 <= sub["top"] and sub["bottom"] <= acts[0]["top"] + 1, (h1, sub, acts)
        assert len({a["top"] for a in acts}) == 1 and all(a["height"] == 44 for a in acts), acts
        assert acts[0]["left"] >= 0 and acts[-1]["right"] <= width, acts
        assert page.evaluate("document.documentElement.scrollWidth") <= width
        fits = page.evaluate(
            "[...document.querySelectorAll('.al-acts button, .al-acts a')].every(b => b.scrollWidth <= b.clientWidth)"
        )
        assert fits  # no word is cut inside its button
        # marking them read takes Mark all read away (nothing left for it); Clear all stays
        page.locator("[data-al-all=read_all]").click()
        page.wait_for_function("() => document.querySelector('[data-al-all=read_all]').disabled")
        acts = page.evaluate(SHOWN, ".al-acts button, .al-acts a")
        assert [a["text"] for a in acts] == ["Clear all", "Settings"], acts
        assert errors == []
        browser.close()


def test_alerts_actions_keep_their_words_on_a_computer(server: Server) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    sid, _pending, exe = _start(server)
    server.db.add_gateway_alert("user-1", "applied", "Applied · Deck", "Done.", "/history")
    with sync_playwright() as p:
        browser, page, _errors = _page(p, server, sid, 1280, "light", exe)
        open_page(page, f"{server.base}/notifications")
        acts = page.evaluate(SHOWN, ".al-acts button, .al-acts a")
        assert [a["text"] for a in acts] == ["Mark all read", "Clear all", "Settings"], acts
        assert len({a["top"] for a in acts}) == 1
        assert page.get_by_role("button", name="Mark all read", exact=True).count() == 1
        assert page.get_by_role("button", name="Read all", exact=True).count() == 0
        # from 600 px the purpose line is under the title and the actions where they sit beside
        # the title; where they take a line of their own, it comes right under the title and the
        # actions after it (loop pass 5, P33: title, purpose line, then actions)
        (sub,) = page.evaluate(SHOWN, "main .al-head > .ui-sub")
        (h1,) = page.evaluate(SHOWN, "main h1")
        assert sub["top"] >= h1["bottom"] - 1, (h1, sub, acts)
        if acts[0]["top"] >= h1["bottom"] - 2:
            assert sub["bottom"] <= acts[0]["top"] + 1, (h1, sub, acts)
        else:
            assert sub["top"] >= acts[0]["bottom"] - 12, (h1, sub, acts)
        browser.close()


def test_binder_picked_view_has_no_hole_under_its_title(server: Server) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    sid, _pending, exe = _start(server)
    with sync_playwright() as p:
        browser, page, _errors = _page(p, server, sid, 1280, "light", exe)
        open_page(page, f"{server.base}/binder?show=all")
        (h1,) = page.evaluate(SHOWN, ".bn-top h1")
        (switch,) = page.evaluate(SHOWN, ".bn-main .hubseg")
        # the switch follows the title (0.7.48 left 110 px between them)
        assert 0 <= switch["top"] - h1["bottom"] <= 32, (h1, switch)
        browser.close()


def test_home_title_keeps_its_size_and_the_headings_sit_over_their_panels(server: Server) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    sid, _pending, exe = _start(server)
    with sync_playwright() as p:
        browser, page, _errors = _page(p, server, sid, 412, "light", exe)
        open_page(page, f"{server.base}/")
        size = page.evaluate(
            "parseFloat(getComputedStyle(document.querySelector('.home .hero h1')).fontSize)"
        )
        (h1,) = page.evaluate(SHOWN, ".home .hero h1")
        (sub,) = page.evaluate(SHOWN, ".home .hero .ui-sub")
        (new,) = page.evaluate(SHOWN, ".home .hero > a.btn")
        # the title at the standard's 2rem; New deck rides on the title's row (UI-STD "Rows of
        # controls"), the purpose line under both (loop pass 1, P1.2)
        assert size == 28, size
        assert new["top"] < h1["bottom"] and new["left"] >= h1["right"], (new, h1)
        assert sub["top"] >= max(h1["bottom"], new["bottom"]) - 1, (sub, h1, new)
        (head,) = page.evaluate(SHOWN, ".home-decks > .list-head")
        (panel,) = page.evaluate(SHOWN, ".home-decks > .panel")
        assert head["text"].startswith("My decks") and head["bottom"] <= panel["top"], (head, panel)
        assert page.locator(".home-decks > .panel h2").count() == 0
        browser.close()
        # a computer: the two sections start level, their headings on one line
        browser, page, _errors = _page(p, server, sid, 1280, "light", exe)
        open_page(page, f"{server.base}/")
        (panel,) = page.evaluate(SHOWN, ".home-decks > .panel")
        first = page.evaluate(SHOWN, ".home .needs li")[0]
        assert abs(panel["top"] - first["top"]) <= 4, (panel, first)
        browser.close()


def test_scan_page_keeps_the_camera_on_a_phones_first_screen(server: Server) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    sid, _pending, exe = _start(server)
    server.db.delete_pref("user-1", "scan.intro")
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 412, "light", exe)
        open_page(page, f"{server.base}/scan", idle=False)
        page.wait_for_function("() => window.__scan && window.__scan.showTab")
        # the first visit: the steps in short as a notice with its ×, the capsule under it folded
        note = page.locator("#scan-first")
        assert note.count() == 1 and "check the list" in note.inner_text()
        intro = page.evaluate(
            """() => { const d = document.querySelector('#intro'), cs = getComputedStyle(d);
              return {open: d.open, edge: cs.borderTopWidth, pad: cs.paddingLeft}; }"""
        )
        assert intro == {"open": False, "edge": "0px", "pad": "0px"}, intro  # a capsule, not a panel
        top = page.locator("#camera").bounding_box()["y"]
        assert top < 500, top
        chips = page.evaluate(SHOWN, ".scan-opts .switch")
        assert [c["text"] for c in chips] == ["Foil", "Auto"] and all(c["width"] < 90 for c in chips), chips
        note.locator(".close").click()
        assert page.locator("#scan-first").count() == 0
        # the capsule opens the steps in place; Got it takes them away
        page.locator("#intro > summary").click()
        assert page.locator("#intro .steps li").count() == 3
        assert errors == []
        browser.close()


@pytest.mark.parametrize("width", [412, 673])
def test_a_folders_way_back_is_one_row_over_its_heading(server: Server, width: int) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    sid, _pending, exe = _start(server)
    with sync_playwright() as p:
        browser, page, _errors = _page(p, server, sid, width, "light", exe)
        open_page(page, f"{server.base}/decks?folder=501")
        # the way back at the page's top, above the title, as on every page (C5 of the 0.7.48
        # round 2); the folder's own heading further down
        (back,) = page.evaluate(SHOWN, "main a.ui-back")
        (title,) = page.evaluate(SHOWN, "main h1")
        (head,) = page.evaluate(SHOWN, "#fv-here")
        assert back["text"] == "Decks" and back["bottom"] <= title["top"] < head["top"], (back, title, head)
        assert head["text"].startswith("Commander decks in progress") and head["text"].endswith("1 deck")
        assert "›" not in page.locator("#decks-list").inner_text()
        size = page.evaluate("getComputedStyle(document.querySelector('#fv-here')).fontSize")
        assert size == "16.8px"  # the section heading's 1.2rem
        browser.close()


def test_a_watchlist_rows_main_action_is_its_chevron_on_a_phone(server: Server) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    sid, _pending, exe = _start(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 412, "light", exe)
        open_page(page, f"{server.base}/watchlist")
        more = page.locator(".w-t .tr .more").first
        box = more.bounding_box()
        assert box["width"] == 44 and box["height"] >= 44, box
        assert more.inner_text().strip() == "›" and "chart and alert" in more.get_attribute("aria-label")
        (name,) = page.evaluate(SHOWN, ".w-t .tr:not(.wgrp) .title .t")[:1]
        assert name["width"] >= 150, name  # the name has the row (it had 125 px beside the button)
        more.click()
        assert more.get_attribute("aria-expanded") == "true"
        assert more.locator(".chev").count() == 1  # the script kept the chevron
        assert errors == []
        browser.close()
        browser, page, _errors = _page(p, server, sid, 1280, "light", exe)
        open_page(page, f"{server.base}/watchlist")
        more = page.locator(".w-t .tr .more").first
        assert more.inner_text().strip() == "Details"
        more.click()
        assert more.inner_text().strip() == "Close"
        browser.close()


def test_a_forms_main_action_takes_a_phones_row(server: Server) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    sid, _pending, exe = _start(server)
    with sync_playwright() as p:
        browser, page, _errors = _page(p, server, sid, 412, "light", exe)
        open_page(page, f"{server.base}/binder/settings")
        (save,) = page.evaluate(SHOWN, ".bn-save .primary")
        (form,) = page.evaluate(SHOWN, ".bn-save")
        assert save["width"] == form["width"] >= 300, (save, form)
        open_page(page, f"{server.base}/install?for=chatgpt")
        for btn, row in zip(
            page.evaluate(SHOWN, ".inst .actions .btn-primary"),
            page.evaluate(SHOWN, ".inst .actions:has(.btn-primary)"),
            strict=True,
        ):
            assert btn["width"] == row["width"], (btn, row)
        browser.close()


def test_a_reports_title_is_one_line_with_its_deck_under_it(server: Server) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    sid, _pending, exe = _start(server)
    with sync_playwright() as p:
        browser, page, _errors = _page(p, server, sid, 412, "light", exe)
        open_page(page, f"{server.base}/history/reports/r1")
        (h1,) = page.evaluate(SHOWN, ".rv-title h1")
        (deck,) = page.evaluate(SHOWN, ".rv-title .rv-deck")
        assert h1["text"] == "Deck test report" and h1["height"] <= 40, h1
        assert deck["text"].startswith("Aesi, Tyrant of Gyre Strait") and deck["top"] >= h1["bottom"]
        whole = page.evaluate(
            "(() => { const e = document.querySelector('.rv-deck'); return e.scrollHeight <= e.clientHeight + 1; })()"
        )
        assert whole  # the deck's name is not cut
        backs = page.evaluate(SHOWN, "main a.ui-back")
        assert [b["text"] for b in backs] == ["Reports"]
        acts = [a["text"] for a in page.evaluate(SHOWN, ".rv-acts > a.btn")]
        assert acts[:2] == ["Open the deck", "Deck history"], acts
        browser.close()


def test_a_profiles_follow_button_is_one_word(server: Server) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    sid, _pending, exe = _start(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1280, "light", exe)
        open_page(page, f"{server.base}/users/{LONGUSER}")
        btn = page.locator("[data-social=follow]")
        assert btn.inner_text().strip() in ("Follow", "Following")
        assert btn.get_attribute("aria-label").endswith(LONGUSER)
        assert btn.bounding_box()["width"] < 160
        assert errors == []
        browser.close()


def test_admin_settings_chips_share_the_forms_column(server: Server) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    sid, _pending, exe = _start(server)
    with sync_playwright() as p:
        browser, page, _errors = _page(p, server, sid, 1280, "light", exe)
        open_page(page, f"{server.base}/admin/settings")
        (nav,) = page.evaluate(SHOWN, ".set-nav")
        group = page.evaluate(SHOWN, ".set-group")[0]
        assert (nav["left"], nav["right"]) == (group["left"], group["right"]), (nav, group)
        # the admin pages' wide column, its left edge the title's (loop pass 4, A42: the 44rem
        # column centred under the 1200 px title was the finding)
        assert nav["width"] > 1000, nav
        browser.close()
