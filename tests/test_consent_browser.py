"""Real-browser check of the CIMD consent page in headless Chromium (Playwright).

Chromium applies the page's form-action CSP to the redirect that follows a form
POST, so Approve (to the identity provider) and Deny (back to the client) are
exercised with real clicks. The gateway runs over HTTP on a local port, and a
second local server stands in for both the identity provider's sign-in page and
the client's redirect target, so the final navigation is a real one that the
browser either completes or refuses. Skipped without a Chromium build.
"""

from __future__ import annotations

import glob
import json
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, Response
from starlette.routing import Route

from mtg_gateway.app import create_app
from mtg_gateway.db import Database
from mtg_gateway.oidc import OIDCClient, pkce_pair

from .conftest import (
    CLIENT_ID,
    CLIENT_SECRET,
    IDP,
    FakeIdP,
    guard_page_focused,
    guard_ready_for_tap,
    make_settings,
)
from .test_cimd import CLIENT_URL, DocHost, document
from .test_scan_browser import _free_port, _serve
from .waits import open_page

pytest.importorskip("playwright")


def _chromium_path() -> str | None:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        if Path(p.chromium.executable_path).exists():
            return None
    for pattern in ("/opt/pw-browsers/chromium-*/chrome-linux/chrome", "/usr/bin/chromium*"):
        hits = sorted(glob.glob(pattern))
        if hits:
            return hits[-1]
    return "missing"


async def _outside(request: Request) -> Response:
    """Everything the browser is sent to off the gateway: the IdP's sign-in page, the client."""
    return PlainTextResponse(f"outside:{request.url.path}")


class _LocalIdP(FakeIdP):
    """The fake IdP, advertising a sign-in page the browser can really reach."""

    def __init__(self, authorize_url: str) -> None:
        super().__init__()
        self.authorize_url = authorize_url

    async def discovery(self, req: Request) -> Response:
        data = await super().discovery(req)
        body = json.loads(data.body)
        body["authorization_endpoint"] = self.authorize_url
        return JSONResponse(body)


class Server:
    def __init__(self, tmp_path: Path):
        self.port = _free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        self.outside_port = _free_port()
        self.outside = f"http://127.0.0.1:{self.outside_port}"
        self.redirect = f"{self.outside}/cb"
        settings = make_settings(
            tmp_path, public_url=self.base, allowed_hosts=["127.0.0.1", f"127.0.0.1:{self.port}"]
        )
        self.db = Database(settings.db_path)
        self.idp = _LocalIdP(f"{self.outside}/application/o/authorize/")
        idp_http = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.idp.app), base_url="https://idp.test"
        )
        oidc = OIDCClient(
            IDP, CLIENT_ID, CLIENT_SECRET, settings.callback_url, settings.oidc_scopes, http=idp_http
        )
        self.docs = DocHost()
        self.docs.serve(body=document(redirect_uris=[self.redirect]))
        self.app = create_app(settings, db=self.db, oidc=oidc, cimd=self.docs.fetcher())
        outside_app = Starlette(routes=[Route("/{rest:path}", _outside, methods=["GET"])])
        self.servers = [
            uvicorn.Server(uvicorn.Config(self.app, host="127.0.0.1", port=self.port, log_level="warning")),
            uvicorn.Server(
                uvicorn.Config(outside_app, host="127.0.0.1", port=self.outside_port, log_level="warning")
            ),
        ]
        self.threads = [
            threading.Thread(target=_serve(s, port), daemon=True)
            for s, port in zip(self.servers, (self.port, self.outside_port), strict=True)
        ]

    def start(self) -> None:
        for t in self.threads:
            t.start()
        for url in (f"{self.base}/healthz", f"{self.outside}/healthz"):
            for _ in range(100):
                try:
                    if httpx.get(url, timeout=1).status_code == 200:
                        break
                except httpx.HTTPError:
                    time.sleep(0.1)  # fixed wait: poll interval of the start-up loop (100 tries)
            else:
                raise RuntimeError(f"{url} did not come up")

    def stop(self) -> None:
        for s in self.servers:
            s.should_exit = True
        for t in self.threads:
            t.join(timeout=10)

    def authorize_url(self) -> str:
        _verifier, challenge = pkce_pair()
        q = {
            "client_id": CLIENT_URL,
            "redirect_uri": self.redirect,
            "response_type": "code",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": "cs1",
        }
        return f"{self.base}/authorize?" + "&".join(
            f"{k}={httpx.QueryParams({k: v})[k]}" for k, v in q.items()
        )


def _unlock(page) -> None:
    """Use the page like a person: the click guard (clickguard.js) enables the buttons only
    after the page has been visible and focused for a moment and the pointer has moved."""
    page.wait_for_selector("form.guarded")
    page.mouse.move(5, 5)
    page.mouse.move(60, 90, steps=5)


def _chromium_or_skip() -> str | None:
    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    return exe


def _launch(p, exe: str | None):
    # The cards run in a sandboxed iframe, which Chromium puts in a process of its own
    # (IsolateSandboxedIframes). Playwright's request routing reaches such a frame a moment after
    # it starts, so under load a card's first fetch could leave before the test's routes were on
    # it and go to the real network (net::ERR_NAME_NOT_RESOLVED for mtg.test): the 0.7.27 review's
    # flaky test_deck_card_groups_by_category_and_shows_rules_text_on_tap (7 card loads in 200 went
    # out unrouted on a busy machine). Kept in the page's process, the frame is routed from its
    # first request (0 in 200).
    args = ["--disable-features=IsolateSandboxedIframes"]
    if exe:
        return p.chromium.launch(executable_path=exe, args=["--no-sandbox", *args])
    return p.chromium.launch(args=args)


@pytest.fixture
def server(tmp_path: Path):
    s = Server(tmp_path)
    s.start()
    try:
        yield s
    finally:
        s.stop()


def test_consent_buttons_navigate_off_site(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")

    with sync_playwright() as p:
        browser = (
            p.chromium.launch(executable_path=exe, args=["--no-sandbox"]) if exe else p.chromium.launch()
        )
        try:
            page = browser.new_page()
            console: list[str] = []
            page.on("console", lambda m: console.append(m.text))

            # Approve: the browser must end up at the identity provider's sign-in page.
            open_page(page, server.authorize_url(), idle=False)
            assert "Example Assistant" in page.content()
            _unlock(page)
            page.get_by_role("button", name="Approve and sign in").click()
            page.wait_for_url(f"{server.outside}/application/o/authorize/**", timeout=10_000)
            assert "outside:/application/o/authorize/" in page.content()

            # Deny: the browser must end up back at the client with access_denied.
            open_page(page, server.authorize_url(), idle=False)
            _unlock(page)
            page.get_by_role("button", name="Deny").click()
            page.wait_for_url(f"{server.outside}/cb**", timeout=10_000)
            parsed = urlparse(page.url)
            assert f"{parsed.scheme}://{parsed.netloc}{parsed.path}" == server.redirect
            q = parse_qs(parsed.query)
            assert q["error"] == ["access_denied"] and q["state"] == ["cs1"]
            assert not [m for m in console if "form-action" in m or "Refused" in m], console
        finally:
            browser.close()


APPROVE = "form.guarded button[value=approve]"


def test_consent_click_guard_defeats_a_double_click_swap(server: Server) -> None:
    """Double-clickjacking: a click that lands right after the window shows the consent page
    hits a disabled button. The buttons unlock only after the page was visible and focused for
    a moment and the pointer moved, and lock again when the window loses focus."""
    from playwright.sync_api import expect, sync_playwright

    exe = _chromium_or_skip()
    with sync_playwright() as p:
        browser = _launch(p, exe)
        try:
            page = browser.new_page()
            errors: list[str] = []
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            open_page(page, server.authorize_url(), idle=False)
            page.wait_for_selector(APPROVE)
            assert page.is_disabled(APPROVE)
            page.locator(APPROVE).scroll_into_view_if_needed()  # the panel is taller than 720 px
            box = page.locator(APPROVE).bounding_box()
            assert box is not None
            # The window is swapped in now: a blur stands for it having been away, and the clocks
            # restart here. Without this the page's clock started when the script ran, and on a
            # slow runner the click below came more than the dwell time later; the click itself
            # then counted as the person's move, and the buttons unlocked during the wait (CI;
            # reproduced by waiting 500 ms before the click).
            guard_page_focused(page)
            page.evaluate(
                "() => { window.dispatchEvent(new Event('blur')); window.__swappedAt = performance.now(); }"
            )
            # The "second click" of a double-click, at once, where the button is.
            page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
            # fixed wait: a negative check: the swapped-in click submits nothing within 400 ms
            page.wait_for_timeout(400)
            assert page.url.startswith(f"{server.base}/authorize/confirm"), page.url
            since = page.evaluate("() => performance.now() - window.__swappedAt")
            assert page.is_disabled(APPROVE), f"unlocked {since:.0f} ms after the swap"
            # A person who keeps using the page (moving the pointer) gets working buttons.
            page.mouse.move(10, 10)
            page.mouse.move(80, 120, steps=4)
            expect(page.locator(APPROVE)).to_be_enabled(timeout=5000)
            # Losing focus (a window swap, another tab) locks them again.
            page.evaluate("window.dispatchEvent(new Event('blur'))")
            assert page.is_disabled(APPROVE)
            assert not [e for e in errors if "Content Security Policy" in e or "Refused" in e], errors
        finally:
            browser.close()


class _Clock:
    """The click guard's clock, moved only by the test: the age a submit has when it reaches the
    gateway no longer depends on how fast the runner is."""

    def __init__(self) -> None:
        self.now = time.time()

    def time(self) -> float:
        return self.now


def test_consent_page_without_javascript_enforces_a_minimum_delay(
    server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With scripts off, the <noscript> form works, but the server refuses (and shows the page
    again for) a submit that arrives faster than a person can read the page.

    The guard's clock is the test's: on a loaded runner (8 workers) the first click once reached
    the gateway more than MIN_FORM_AGE after the page was drawn and was rightly accepted."""
    from playwright.sync_api import sync_playwright

    from mtg_gateway import clickguard

    clock = _Clock()
    monkeypatch.setattr(clickguard, "time", clock)
    exe = _chromium_or_skip()
    with sync_playwright() as p:
        browser = _launch(p, exe)
        try:
            page = browser.new_context(java_script_enabled=False).new_page()
            open_page(page, server.authorize_url(), idle=False)
            assert not page.locator("form.guarded").is_visible()
            # at once: refused, and the page is shown again (with a new stamp, at this time)
            page.get_by_role("button", name="Approve and sign in").click()
            page.wait_for_load_state()
            assert page.url.startswith(f"{server.base}/authorize/confirm"), page.url  # shown again
            # just under the minimum: still refused
            clock.now += clickguard.MIN_FORM_AGE - 0.05
            page.get_by_role("button", name="Approve and sign in").click()
            page.wait_for_load_state()
            assert page.url.startswith(f"{server.base}/authorize/confirm"), page.url
            # past it: accepted
            clock.now += 1.2
            page.get_by_role("button", name="Approve and sign in").click()
            page.wait_for_url(f"{server.outside}/application/o/authorize/**", timeout=10_000)
        finally:
            browser.close()


def test_consent_on_a_phone_unlocks_with_a_first_tap(server: Server) -> None:
    """Phones have no hover: the first tap starts the guard's clock (and is swallowed, like the
    second click of a swapped double-click), and a later tap approves."""
    from playwright.sync_api import expect, sync_playwright

    exe = _chromium_or_skip()
    with sync_playwright() as p:
        browser = _launch(p, exe)
        try:
            page = browser.new_context(has_touch=True, is_mobile=True).new_page()
            open_page(page, server.authorize_url(), idle=False)
            page.wait_for_selector(APPROVE)
            # fixed wait: past the guard's 800 ms dwell (a timer of clickguard.js the page does not show),
            # so only the touch is missing
            page.wait_for_timeout(1000)
            # Re-lock first: a loaded headless Chromium can emit a mouse move of its own after a
            # late layout, which would count as the unlocking interaction instead of the tap
            # (seen in CI; the next test does the same). The clocks restart from here.
            guard_ready_for_tap(page)
            # fixed wait: past the guard's 800 ms dwell again after the re-lock (its own timer, not shown)
            page.wait_for_timeout(1000)
            page.locator(APPROVE).scroll_into_view_if_needed()  # the panel is taller than 720 px
            box = page.locator(APPROVE).bounding_box()
            assert box is not None
            x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
            page.touchscreen.tap(x, y)
            # fixed wait: a negative check: the unlocking tap's click submits nothing within 100 ms
            page.wait_for_timeout(100)
            assert page.url.startswith(f"{server.base}/authorize/confirm"), page.url
            expect(page.locator(APPROVE)).to_be_enabled(timeout=5000)
            # The tap on the locked button focused <main>, which scrolled the page a little: aim again.
            box = page.locator(APPROVE).bounding_box()
            assert box is not None
            page.touchscreen.tap(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
            page.wait_for_url(f"{server.outside}/application/o/authorize/**", timeout=10_000)
        finally:
            browser.close()


def test_consent_unlocking_tap_is_swallowed_even_when_its_click_comes_late(server: Server) -> None:
    """A busy phone can deliver the click of a tap long after its touchstart, past the settle time.
    The unlocking tap's click is swallowed whatever the timing; the next tap approves."""
    from playwright.sync_api import expect, sync_playwright

    exe = _chromium_or_skip()
    with sync_playwright() as p:
        browser = _launch(p, exe)
        try:
            page = browser.new_context(has_touch=True, is_mobile=True).new_page()
            open_page(page, server.authorize_url(), idle=False)
            page.wait_for_selector(APPROVE)
            # fixed wait: past the guard's 800 ms dwell (a timer of clickguard.js the page does not show)
            page.wait_for_timeout(1000)
            # The touch by itself, then its click a second later (longer than data-settle). The
            # guard is re-locked first, in the same script so nothing can slip in between: a
            # loaded headless Chromium can emit a mouse move of its own after a late layout, and
            # that would count as the unlocking interaction instead of the touch (seen in CI).
            guard_page_focused(page)
            page.evaluate(
                "(sel) => { window.dispatchEvent(new Event('blur'));"
                " const b = document.querySelector(sel);"
                " for (const t of ['touchstart', 'touchend'])"
                " b.dispatchEvent(new TouchEvent(t, {bubbles: true, cancelable: true})); }",
                APPROVE,
            )
            expect(page.locator(APPROVE)).to_be_enabled()
            page.evaluate("(sel) => document.querySelector(sel).click()", APPROVE)
            # fixed wait: a negative check: the unlocking touch's click is swallowed, nothing submits
            # in 300 ms
            page.wait_for_timeout(300)
            assert page.url.startswith(f"{server.base}/authorize/confirm"), page.url
            page.locator(APPROVE).scroll_into_view_if_needed()  # the panel is taller than 720 px
            box = page.locator(APPROVE).bounding_box()
            assert box is not None
            page.touchscreen.tap(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
            page.wait_for_url(f"{server.outside}/application/o/authorize/**", timeout=10_000)
        finally:
            browser.close()
