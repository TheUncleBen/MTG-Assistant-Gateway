from __future__ import annotations

import asyncio
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from mtg_gateway.report_page import changes_placeholder_html

from .test_editor_browser import _link
from .test_history_page import store_report
from .test_scan_browser import _chromium_path
from .test_suggest_browser import Server
from .waits import expect, frame, open_page, settled, sized

pytest.importorskip("playwright")

APPLY = ".ui-bar button[name=action][value=apply]"
REJECT = ".ui-bar button[name=action][value=reject]"


@pytest.fixture(scope="module")
def browser() -> Iterator:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        yield b
        b.close()


@pytest.fixture
def server(tmp_path: Path) -> Iterator[Server]:
    s = Server(tmp_path, writes_enabled=True)
    s.start()
    try:
        yield s
    finally:
        s.stop()


@pytest.fixture
def new_page(browser, server: Server) -> Iterator:
    opened = []

    def make(sid: str, width: int = 1280, **over: object):
        ctx = browser.new_context(viewport={"width": width, "height": 900}, **over)
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        opened.append(ctx)
        return ctx.new_page()

    yield make
    for ctx in opened:
        ctx.close()


def _png(size: int) -> dict:
    head = b"\x89PNG\r\n\x1a\n"
    return {"name": "me.png", "mimeType": "image/png", "buffer": head + b"0" * (size - len(head))}


def test_a_signed_out_switch_press_says_signed_out_in_the_sites_words(server: Server, new_page) -> None:
    page = new_page(_link(server))
    open_page(page, f"{server.base}/account/details/email")
    page.route("**/account/profile", lambda r: r.fulfill(status=401, body=""))
    switch = page.locator("form[data-saves] .switch").first
    checked = page.locator("form[data-saves] input[type=checkbox]").first
    before = checked.is_checked()
    switch.click()
    toast = page.locator(".toast:not(.session-toast)")
    toast.wait_for(timeout=5000)
    assert toast.inner_text().strip().startswith("You're signed out"), toast.inner_text()
    assert checked.is_checked() == before


def test_a_picture_over_archidekts_1mb_limit_is_refused_in_the_box_before_sending(
    server: Server, new_page
) -> None:
    page = new_page(_link(server))
    sent: list[str] = []
    page.on("request", lambda r: sent.append(r.url) if r.method == "POST" else None)
    open_page(page, f"{server.base}/account/details/profile")
    page.locator("[data-box-open='picture']").click()
    page.locator("#picture").wait_for()
    use, err = page.locator("#pr-use"), page.locator("#picture #pr-err")
    page.locator("#pr-file").set_input_files(_png(1_000_000))
    expect(use).to_be_enabled()
    assert not err.is_visible()
    page.locator("#pr-file").set_input_files(_png(1_000_001))
    expect(err).to_be_visible()
    assert "1 MB" in err.inner_text() and use.is_disabled()
    page.locator("#pr-file").set_input_files({"name": "me.gif", "mimeType": "image/gif", "buffer": b"GIF89a"})
    expect(err).to_contain_text("PNG")
    assert err.is_visible() and page.locator(".toast").count() == 0
    assert sent == []


def _propose(server: Server, *names: str) -> list[str]:
    decks = server.app.state.gateway.decks

    async def make() -> list[str]:
        out = []
        for name in names:
            p = await decks.propose("user-1", "42", [{"action": "add", "card_name": name}])
            out.append(p["proposal_id"])
        return out

    with ThreadPoolExecutor(1) as other:
        return other.submit(asyncio.run, make()).result()


def _posts(page) -> list[tuple[str, str]]:
    seen: list[tuple[str, str]] = []
    page.on(
        "request",
        lambda r: (
            seen.append((r.headers.get("content-type", ""), r.post_data or ""))
            if r.method == "POST" and r.url.endswith("/proposals/select")
            else None
        ),
    )
    return seen


def _pick(page, pid: str) -> None:
    page.locator(f"input[name=pick][value='{pid}']").check()


def _checked(page) -> list[str]:
    return page.eval_on_selector_all("input[name=pick]:checked", "els => els.map(e => e.value)")


def test_the_bar_buttons_wait_for_a_checked_row_and_keep_it_takes_the_focus(server: Server, new_page) -> None:
    sid = _link(server)
    opt, _signet = _propose(server, "Opt", "Arcane Signet")
    page = new_page(sid)
    open_page(page, f"{server.base}/proposals")
    apply, reject = page.locator(APPLY).first, page.locator(REJECT).first
    assert apply.is_disabled() and reject.is_disabled()
    _pick(page, opt)
    assert apply.is_enabled() and reject.is_enabled()
    reject.click()
    box = page.locator(".mtgbox[role=dialog]:not([hidden])")
    box.wait_for()
    settled(page)
    assert box.locator("textarea").count() == 1
    assert page.evaluate("() => document.activeElement.textContent.trim()") == "Keep it"


def _lines_of(page, button) -> list[float]:
    return button.evaluate(
        "b => { const now = b.textContent, h = b.offsetHeight;"
        " b.textContent = b.getAttribute('data-label') + ' 2';"
        " const s = b.offsetHeight; b.textContent = now; return [h, s]; }"
    )


@pytest.mark.parametrize("width", [1280, 390, 344, 320])
def test_the_long_apply_label_never_takes_more_lines_than_the_short_one(
    server: Server, new_page, width: int
) -> None:
    sid = _link(server)
    opt, signet = _propose(server, "Opt", "Arcane Signet")
    page = new_page(sid, width, has_touch=width < 900)
    open_page(page, f"{server.base}/proposals")
    for root in ("100%", "150%", "200%", "250%", "300%"):
        page.evaluate(sized("s => { document.documentElement.style.fontSize = s; }"), root)
        for pid in (opt, signet):
            page.locator(f"input[name=pick][value='{pid}']").evaluate("i => { i.checked = false; }")
        for pid in (opt, signet):
            page.locator(f"input[name=pick][value='{pid}']").evaluate(
                "i => { i.checked = true; i.dispatchEvent(new Event('change', {bubbles: true})); }"
            )
        button = page.locator(f"{APPLY}[data-long]").first
        now, short = _lines_of(page, button)
        assert now <= short + 2, (root, button.inner_text(), now, short)
        if width == 1280 and root == "100%":
            assert button.inner_text().strip().endswith("2 changes")


def test_without_the_click_guard_no_box_is_asked_for_and_the_confirm_page_asks(
    server: Server, new_page
) -> None:
    sid = _link(server)
    opt, _ = _propose(server, "Opt", "Arcane Signet")
    page = new_page(sid)
    page.route("**/static/clickguard.js*", lambda r: r.abort())
    sent = _posts(page)
    open_page(page, f"{server.base}/proposals")
    assert page.evaluate("() => !window.MtgGuard && !!window.MtgBox")
    _pick(page, opt)
    with page.expect_navigation():
        page.locator(APPLY).first.click()
    assert len(sent) == 1 and "box=1" not in sent[0][1], sent
    assert page.locator("#apply-box").count() == 0


def test_the_box_apply_is_asked_urlencoded_and_stays_locked_until_the_box_is_used(
    server: Server, new_page
) -> None:
    sid = _link(server)
    opt, _ = _propose(server, "Opt", "Arcane Signet")
    page = new_page(sid)
    page.clock.install()
    sent = _posts(page)
    open_page(page, f"{server.base}/proposals")
    page.mouse.move(100, 100)
    page.clock.run_for(2000)
    _pick(page, opt)
    page.locator(APPLY).first.click()
    button = page.locator("#apply-box button[value=apply]")
    button.wait_for()
    assert sent[0][0].startswith("application/x-www-form-urlencoded"), sent
    page.clock.run_for(3000)
    assert button.get_attribute("aria-disabled") == "true"
    page.mouse.move(200, 200)
    page.clock.run_for(3000)
    assert button.get_attribute("aria-disabled") is None


def test_a_row_menus_apply_keeps_its_row_checked_while_the_server_is_asked(server: Server, new_page) -> None:
    sid = _link(server)
    opt, signet = _propose(server, "Opt", "Arcane Signet")
    page = new_page(sid)
    held: list = []
    page.route("**/proposals/select", lambda r: held.append(r))
    open_page(page, f"{server.base}/proposals")
    _pick(page, opt)
    row = page.locator(".pr-table .tr:not(.th):not(.group)", has_text="Arcane Signet").first
    row.locator("a.kebab").click()
    with page.expect_request("**/proposals/select"):
        page.locator(".ctxmenu [role=menuitem]", has_text="Apply").click()
    page.evaluate("() => document.body.appendChild(document.createElement('div'))")
    frame(page)
    assert _checked(page) == [signet]
    held[0].continue_()
    page.locator("#apply-box[role=dialog]:not([hidden])").wait_for()
    assert _checked(page) == [signet]
    page.keyboard.press("Escape")
    page.wait_for_function("v => document.querySelector(`input[name=pick][value='${v}']`).checked", arg=opt)
    assert _checked(page) == [opt]


def test_a_rejecting_box_stays_busy_and_a_page_shown_again_from_cache_asks_again(
    server: Server, new_page
) -> None:
    sid = _link(server)
    opt, _ = _propose(server, "Opt", "Arcane Signet")
    page = new_page(sid)
    page.route("**/proposals/select", lambda r: r.fulfill(status=204))
    open_page(page, f"{server.base}/proposals")
    _pick(page, opt)
    box = page.locator(".mtgbox-scrim:not(.out) .mtgbox[role=dialog]")
    page.locator(REJECT).first.click()
    box.wait_for()
    with page.expect_request("**/proposals/select"):
        box.locator(".acts button", has_text="Reject").evaluate("b => b.click()")
    frame(page)
    assert box.count() == 1 and box.locator(".acts button:not([disabled])").count() == 0
    added = "form.wform input[type=hidden]:is([name=sure], [name=reason], [name=action])"
    assert page.locator(added).count() == 3
    page.evaluate("() => dispatchEvent(new PageTransitionEvent('pageshow', {persisted: true}))")
    assert page.locator(added).count() == 0
    expect(box).to_have_count(0)
    page.locator(REJECT).first.click()
    expect(box).to_have_count(1)


@pytest.mark.parametrize(
    ("answer", "left"),
    [("", 0), ("<div class='rv-changed'>One card came in.</div>", 1)],
    ids=["an-empty-answer-takes-the-placeholder-away", "an-answer-takes-its-place"],
)
def test_the_changed_since_test_placeholder_follows_the_decks_answer(
    server: Server, new_page, answer: str, left: int
) -> None:
    page = new_page(server.sign_in())
    body = changes_placeholder_html("rep_x") + "<script src='/static/report.js' defer></script>"
    page.route("**/history/reports/rep_x", lambda r: r.fulfill(content_type="text/html", body=body))
    page.route("**/history/reports/rep_x/changes", lambda r: r.fulfill(content_type="text/html", body=answer))
    with page.expect_response("**/changes"):
        open_page(page, f"{server.base}/history/reports/rep_x", idle=False)
    page.wait_for_function("() => !document.querySelector('[data-changes-url]')")
    assert page.locator(".rv-changed").count() == left


def test_load_more_reports_goes_away_when_the_next_page_has_no_reports_left(server: Server, new_page) -> None:
    sid = _link(server)
    now = int(time.time())
    for i in range(30):
        store_report(server.db, "user-1", f"rep_{i:02}", taken_at=now - i * 100)
    page = new_page(sid)
    open_page(page, f"{server.base}/reports")
    more = page.locator(".reports-page [data-load-more]")
    assert more.count() == 1
    with server.db.tx() as c:
        c.execute("DELETE FROM reports")
    more.click()
    page.wait_for_function("() => !!document.querySelector('.reports-page .rp-empty')")
    assert page.locator(".reports-page .loadmore").count() == 0


def test_a_hidden_tab_does_not_ask_how_the_running_test_is_going(server: Server, new_page) -> None:
    sid = _link(server)
    store_report(server.db, "user-1", "rep_run", goldfish=None)
    with server.db.tx() as c:
        c.execute(
            "UPDATE reports SET forge_state = 'running', forge_json = ? WHERE id = 'rep_run'",
            ('{"state": "running", "job_id": "job-1", "games_requested": 5}',),
        )
    page = new_page(sid)
    page.clock.install()
    asked: list[str] = []
    page.on("request", lambda r: asked.append(r.url) if "/history/running" in r.url else None)
    open_page(page, f"{server.base}/decks/42")
    assert page.locator("[data-running-live]").count() == 1
    page.evaluate("() => Object.defineProperty(document, 'hidden', {configurable: true, get: () => true})")
    page.clock.run_for(12000)
    frame(page)
    assert asked == []
    with page.expect_request("**/history/running*"):
        page.evaluate(
            "() => { delete document.hidden; document.dispatchEvent(new Event('visibilitychange')); }"
        )
        page.clock.run_for(6000)
