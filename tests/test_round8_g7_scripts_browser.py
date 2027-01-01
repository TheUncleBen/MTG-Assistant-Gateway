from __future__ import annotations

from typing import Any

import pytest

from .kept_browser import borrowed, one_browser  # noqa: F401
from .test_cardsearch_browser import _chromium, _page
from .test_overflow_sweep_browser import _seed
from .test_overflow_sweep_browser import server as server
from .waits import back_page, open_page, page_ready, poll

pytest.importorskip("playwright")


def frame(body: str, script: str) -> str:
    return f"<!doctype html><html><body>{body}<script src='/static/{script}'></script></body></html>"


def later(page: Any, done: Any) -> None:
    def step() -> bool:
        page.clock.run_for(5_000)
        return done()

    poll(page, step, timeout=8000)


@pytest.fixture
def page(server: Any):
    sid, _ = _seed(server)
    with borrowed() as p:
        browser, page, errors = _page(p, server, sid, 1280, "light", _chromium())
        yield page
        browser.close()
    assert errors == []


def test_a_running_test_is_asked_about_again_after_a_lost_answer(server: Any, page: Any) -> None:
    asked: list[int] = []

    def answer(route: Any) -> None:
        asked.append(1)
        if len(asked) < 3:
            route.abort()
            return
        shown = "<div data-running-live='home' data-ids='1'>Nearly done</div>"
        route.fulfill(json={"ok": True, "live": True, "html": shown})

    page.clock.install()
    page.route("**/history/running?*", answer)
    body = frame("<div data-running-live='home' data-ids='1'>Running</div>", "running-live.js")
    page.route("**/live-test", lambda r: r.fulfill(content_type="text/html", body=body))
    page.goto(f"{server.base}/live-test", wait_until="domcontentloaded")
    later(page, lambda: len(asked) >= 4)


@pytest.mark.parametrize("lost", ["abort", "500"])
def test_an_apply_is_asked_about_again_after_a_lost_answer(server: Any, page: Any, lost: str) -> None:
    asked: list[int] = []

    def answer(route: Any) -> None:
        if route.request.resource_type == "document":
            body = frame("<div id='a' data-applied-live>Applying</div>", "applied-live.js")
            route.fulfill(content_type="text/html", body=body)
            return
        asked.append(1)
        if len(asked) < 3:
            if lost == "abort":
                route.abort()
            else:
                route.fulfill(status=500, body="")
            return
        route.fulfill(content_type="text/html", body="<div id='a'>Applied</div>")

    page.clock.install()
    page.route("**/live-test", answer)
    page.goto(f"{server.base}/live-test", wait_until="domcontentloaded")
    later(page, lambda: page.locator("#a").inner_text() == "Applied")
    assert len(asked) == 3


def test_forge_games_are_asked_about_again_after_a_lost_answer(server: Any, page: Any) -> None:
    asked: list[int] = []

    def answer(route: Any) -> None:
        asked.append(1)
        route.abort() if len(asked) < 3 else route.fulfill(json={"ok": True})

    page.clock.install()
    page.route("**/api/v1/reports/r9/forge", answer)
    body = frame("<div id='rep-forge' data-forge-live data-report-id='r9'>Running</div>", "forge-live.js")
    page.route("**/live-test", lambda r: r.fulfill(content_type="text/html", body=body))
    page.goto(f"{server.base}/live-test", wait_until="domcontentloaded")
    later(page, lambda: len(asked) >= 3)


def ticked(page: Any, server: Any) -> None:
    open_page(page, f"{server.base}/proposals")
    boxes = page.locator("form.wform input[name=pick]")
    assert boxes.count() > 1
    boxes.nth(0).check()
    boxes.nth(1).check()


def test_after_back_the_bar_stands_with_its_ticks(server: Any, page: Any) -> None:
    ticked(page, server)
    bar = page.locator("form.wform .ui-bar").first
    assert bar.is_visible()
    open_page(page, f"{server.base}/account")
    back_page(page)
    assert page.locator("form.wform input[name=pick]:checked").count() == 2
    page.locator("form.wform .ui-bar").first.wait_for(state="visible", timeout=5000)


def test_two_changes_are_kept_as_them(server: Any, page: Any) -> None:
    ticked(page, server)
    page.locator("form.wform .ui-bar button[name=action][value=reject]").first.click()
    page.locator(".mtgbox").wait_for(state="visible")
    words = page.locator(".mtgbox").inner_text()
    assert "Keep them" in words and "Keep it" not in words


def test_one_member_never_hands_a_card_size_to_the_next(server: Any, page: Any) -> None:
    db = server.db
    db.upsert_user("user-7", email="g@example.test", name="Gil", preferred_username="gil", groups=[])
    other = "gil" + "z" * 40
    db.create_browser_session(other, "user-7", 3600)
    open_page(page, f"{server.base}/cards?q=sol")
    spot = page.evaluate("() => document.documentElement.getAttribute('data-card-size-page')")
    with page.expect_response("**/api/v1/prefs"):
        page.evaluate("() => document.querySelector(\"[data-card-size-set='l']\").click()")
    page.context.add_cookies([{"name": "mtg_session", "value": other, "url": server.base}])
    sent: list[str] = []
    page.on("request", lambda r: sent.append(r.post_data or "") if "/api/v1/prefs" in r.url else None)
    open_page(page, f"{server.base}/cards?q=sol")
    assert not [s for s in sent if "card.size" in s]
    assert f"card.size.{spot}" not in db.get_prefs("user-7")


def test_forgetting_the_view_choices_works_without_scripts(server: Any) -> None:
    sid, _ = _seed(server)
    with borrowed() as p:
        browser = p.chromium.launch(executable_path=_chromium(), args=["--no-sandbox"])
        ctx = browser.new_context(java_script_enabled=False)
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        page = ctx.new_page()
        open_page(page, f"{server.base}/account/details/choices")
        page.get_by_text("Forget my view choices").first.click()
        page_ready(page)
        assert page.locator(".mtgbox button[type=submit], .mtgbox form button").first.is_visible()
        browser.close()


def test_a_size_of_the_old_version_stays_with_the_member_who_comes_first(server: Any, page: Any) -> None:
    db = server.db
    db.upsert_user("user-8", email="h@example.test", name="Hal", preferred_username="hal", groups=[])
    other = "hal" + "z" * 40
    db.create_browser_session(other, "user-8", 3600)
    db.set_pref("user-1", "card.size.search", "s")
    open_page(page, f"{server.base}/account")
    page.evaluate("() => localStorage.setItem('mtg.card.size.search', 'l')")
    open_page(page, f"{server.base}/account")
    page.context.add_cookies([{"name": "mtg_session", "value": other, "url": server.base}])
    open_page(page, f"{server.base}/cards?q=sol")
    assert "card.size.search" not in db.get_prefs("user-8")


def test_a_page_without_the_change_counts_as_a_lost_answer(server: Any, page: Any) -> None:
    asked: list[int] = []
    card = "<div id='c' data-applied-live>{}</div>"

    def answer(route: Any) -> None:
        asked.append(1)
        text = {1: card.format("Applying"), 2: "<p>Back soon</p>"}.get(
            len(asked), "<div id='c'>Applied</div>"
        )
        script = "<script src='/static/applied-live.js'></script>"
        route.fulfill(
            content_type="text/html", body=f"<!doctype html><html><body>{text}{script}</body></html>"
        )

    page.clock.install()
    page.route("**/live-test", answer)
    page.goto(f"{server.base}/live-test", wait_until="domcontentloaded")
    later(page, lambda: page.locator("#c").inner_text() == "Applied")
