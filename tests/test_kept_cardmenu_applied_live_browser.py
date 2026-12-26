from __future__ import annotations

from pathlib import Path

import pytest

from .kept_browser import borrowed, one_browser  # noqa: F401
from .test_alerts_center_browser import _exe
from .waits import open_page

pytest.importorskip("playwright")

STATIC = Path(__file__).resolve().parents[1] / "src" / "mtg_gateway" / "static"
KIT = "http://kit.test"

NO_SESSION_STORAGE = (
    "Object.defineProperty(window, 'sessionStorage',"
    " { get() { throw new DOMException('off', 'SecurityError'); } });"
)
WRITES_REFUSED = (
    "Storage.prototype.setItem = Storage.prototype.removeItem ="
    " function () { throw new DOMException('off', 'QuotaExceededError'); };"
)
OWED_PAGE = (
    "<header class='topbar'><span data-who='alice'></span></header>{token}"
    "<form id='out' action='/logout' method='post'></form>"
    "<script src='/static/fetchjson.js'></script>"
    "<script>window.__answers = 0; window.__rejected = [];"
    " const answer = window.MtgFetch.answer;"
    " window.MtgFetch.answer = function () {{ return answer.apply(this, arguments).then((d) => {{"
    " setTimeout(() => {{ window.__answers += 1; }}, 0); return d; }}); }};"
    " document.addEventListener('mtg:rejected', (e) => window.__rejected.push(e.detail.proposal_id));"
    "</script><script src='/static/cardmenu.js'></script>"
)
TOKEN = "<input type='hidden' name='csrf' value='tok'>"


def _kit(page, pages: dict[str, str], seen: list[str], rejects: dict[str, bool] | None = None) -> None:
    def answer(route) -> None:
        req = route.request
        path = req.url.removeprefix(KIT)
        if path.startswith("/static/"):
            body = (STATIC / path.removeprefix("/static/")).read_text(encoding="utf-8")
            route.fulfill(body=body, content_type="text/javascript")
        elif path.startswith("/api/v1/proposals/"):
            seen.append(f"{path} {req.headers.get('x-csrf-token')}")
            if rejects and rejects.get("offline"):
                route.abort()
            else:
                route.fulfill(json={"ok": True})
        else:
            route.fulfill(body=f"<!doctype html>{pages[path]}", content_type="text/html")

    page.route(f"{KIT}/**", answer)


@pytest.fixture
def blank():

    exe = _exe()
    with borrowed() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        page = browser.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        yield page, errors
        browser.close()


def test_noting_and_clearing_an_owed_reject_never_throw_without_storage(blank) -> None:
    page, errors = blank
    _kit(page, {"/deck": OWED_PAGE.format(token=TOKEN)}, [])
    page.add_init_script(WRITES_REFUSED)
    open_page(page, f"{KIT}/deck", idle=False)
    page.evaluate("() => window.MtgMenu.oweReject('p1')")
    page.evaluate(
        "() => document.getElementById('out').dispatchEvent("
        " new Event('submit', { bubbles: true, cancelable: true }))"
    )
    page.evaluate("() => 0")
    assert errors == []


def test_a_settled_reject_is_still_announced_when_storage_refuses_the_write(blank) -> None:
    page, errors = blank
    seen: list[str] = []
    _kit(page, {"/deck": OWED_PAGE.format(token=TOKEN)}, seen)
    open_page(page, f"{KIT}/deck", idle=False)
    page.evaluate("() => window.MtgMenu.oweReject('p1')")
    page.add_init_script(WRITES_REFUSED)
    open_page(page, f"{KIT}/deck", idle=False)
    page.wait_for_function("() => window.__answers === 1")
    assert page.evaluate("() => window.__rejected") == ["p1"] and errors == []


def test_a_page_without_a_token_sends_no_owed_reject_and_the_next_page_does(blank) -> None:
    page, errors = blank
    seen: list[str] = []
    pages = {"/bare": OWED_PAGE.format(token=""), "/deck": OWED_PAGE.format(token=TOKEN)}
    _kit(page, pages, seen)
    open_page(page, f"{KIT}/bare", idle=False)
    page.evaluate("() => window.MtgMenu.oweReject('p1')")
    open_page(page, f"{KIT}/bare", idle=False)
    page.evaluate("() => 0")
    assert seen == []
    open_page(page, f"{KIT}/deck", idle=False)
    page.wait_for_function("() => window.__answers === 1")
    assert seen == ["/api/v1/proposals/p1/reject tok"] and errors == []


def test_a_reject_that_met_no_connection_is_still_owed_on_the_next_page(blank) -> None:
    page, errors = blank
    seen: list[str] = []
    rejects = {"offline": True}
    _kit(page, {"/deck": OWED_PAGE.format(token=TOKEN)}, seen, rejects)
    open_page(page, f"{KIT}/deck", idle=False)
    page.evaluate("() => window.MtgMenu.oweReject('p1')")
    open_page(page, f"{KIT}/deck", idle=False)
    page.wait_for_function("() => window.__answers === 1")
    rejects["offline"] = False
    open_page(page, f"{KIT}/deck", idle=False)
    page.wait_for_function("() => window.__answers === 1")
    assert len(seen) == 2 and page.evaluate("() => window.__rejected") == ["p1"]
    assert errors == []


def test_the_busy_pages_go_back_works_with_storage_off(blank) -> None:
    page, errors = blank
    busy = "<button data-busy-back>Go back</button><script src='/static/busy.js'></script>"
    _kit(page, {"/form": "<p id='form'>The form</p>", "/busy": busy}, [])
    page.add_init_script(NO_SESSION_STORAGE)
    open_page(page, f"{KIT}/form", idle=False)
    open_page(page, f"{KIT}/busy", idle=False)
    page.click("button[data-busy-back]")
    page.wait_for_url(f"{KIT}/form", timeout=5000)
    assert errors == []


LIVE = (
    "<div id='card' data-applied-live><p>Applying.</p></div><script src='/static/applied-live.js'></script>"
)
COUNT_FETCHES = (
    "window.__fetches = 0; const real = window.fetch;"
    " window.fetch = function () { window.__fetches += 1; return real.apply(this, arguments); };"
    " window.__seen = 'visible';"
    " Object.defineProperty(document, 'visibilityState', { get: () => window.__seen });"
)


def test_an_applying_page_asks_nothing_while_its_tab_is_hidden(blank) -> None:
    page, errors = blank
    _kit(page, {"/applied": LIVE}, [])
    page.clock.install()
    page.add_init_script(COUNT_FETCHES)
    open_page(page, f"{KIT}/applied", idle=False)
    page.evaluate("() => { window.__seen = 'hidden'; }")
    page.clock.run_for(30_000)
    assert page.evaluate("() => window.__fetches") == 0
    page.evaluate("() => { window.__seen = 'visible'; }")
    page.clock.run_for(3_000)
    assert page.evaluate("() => window.__fetches") >= 1
    assert errors == []


@pytest.mark.parametrize(
    "outcome,loads",
    [
        ("<p>Done.</p><form class='guarded'><button>Try again</button></form>", True),
        ("<p>Done.</p><form><button>Undo</button></form>", False),
    ],
    ids=["a-guarded-form-needs-a-page-load", "anything-else-is-swapped-in-place"],
)
def test_only_an_outcome_with_a_guarded_form_loads_the_page_again(blank, outcome: str, loads: bool) -> None:
    page, errors = blank
    pages = {"/applied": LIVE}
    _kit(page, pages, [])
    page.clock.install()
    open_page(page, f"{KIT}/applied", idle=False)
    page.evaluate("() => { window.__kept = true; }")
    pages["/applied"] = f"<div id='card'>{outcome}</div>"
    if loads:
        with page.expect_event("load", timeout=5000):
            page.clock.run_for(3_000)
    else:
        page.clock.run_for(3_000)
    page.locator("#card form button").wait_for(timeout=5000)
    assert page.evaluate("() => window.__kept === true") is not loads
    assert errors == []
