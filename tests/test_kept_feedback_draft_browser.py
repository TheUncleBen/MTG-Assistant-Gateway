from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from mtg_gateway.setup_hub import copy_field

from .test_deck_menu_browser import _EXE, _chromium
from .waits import expect, frame, open_page, poll, reload_page

pytest.importorskip("playwright")

STATIC = Path(__file__).resolve().parents[1] / "src" / "mtg_gateway" / "static"
ORIGIN = "http://app.test"


@pytest.fixture(scope="module")
def browser() -> Iterator:
    from playwright.sync_api import sync_playwright

    _chromium()
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=_EXE["path"], args=["--no-sandbox"])
        yield b
        b.close()


@contextmanager
def small_page(
    browser,
    body: str,
    *scripts: str,
    css: str = "",
    init: str = "",
    at: str = "/page",
    width: int = 1280,
    clock: bool = False,
    **context,
) -> Iterator:
    tags = "".join(f"<script src='/static/{name}.js'></script>" for name in scripts)
    html = f"<!doctype html><meta charset='utf-8'><style>{css}</style><body>{body}{tags}</body>"
    ctx = browser.new_context(viewport={"width": width, "height": 800}, **context)
    posts: list[str] = []

    def answer(route) -> None:
        req = route.request
        path = req.url[len(ORIGIN) :].split("?")[0].split("#")[0]
        if req.method == "POST":
            posts.append(req.post_data or "")
            route.fulfill(status=204)
        elif path.startswith("/static/"):
            route.fulfill(content_type="text/javascript", body=(STATIC / path[8:]).read_text())
        elif path == "/nothing":
            route.fulfill(status=204)
        elif path.endswith(".png"):
            route.fulfill(status=404)
        else:
            route.fulfill(content_type="text/html", body=html)

    ctx.route(f"{ORIGIN}/**", answer)
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    if init:
        page.add_init_script(init)
    if clock:
        page.clock.install()
    try:
        open_page(page, ORIGIN + at, idle=False)
        yield page, posts, errors
    finally:
        ctx.close()


def test_an_unticked_disclosure_stops_the_form_before_the_typed_password_is_lost(browser) -> None:
    body = (
        "<form method='post' action='/link'><details data-must-open><summary>Risks</summary>Text</details>"
        "<input type='checkbox' name='accept_risk' required><input type='password' name='password'>"
        "<button>Link</button></form>"
    )
    with small_page(browser, body, "disclosure") as (page, posts, _):
        page.fill("[name=password]", "typed secret")
        page.click("button")
        frame(page)
        assert posts == []
        assert page.input_value("[name=password]") == "typed secret"
        assert page.evaluate("() => document.activeElement.tagName") == "SUMMARY"
        page.click("summary")
        page.check("[name=accept_risk]")
        page.click("button")
        poll(page, lambda: len(posts) == 1)


DRAFT_FORM = (
    "<form method='post' action='/send' data-draft='note'><input name='title' value='Old name'>"
    "<input type='password' name='secret'><button>Send</button></form>"
)


def refusing(store: str, method: str) -> str:
    return (
        f"(() => {{ const real = Storage.prototype.{method}; Storage.prototype.{method} = function (...a) {{"
        f" if (this === window.{store}) throw new DOMException('refused', 'QuotaExceededError');"
        " return real.apply(this, a); }; })()"
    )


def drafts(page) -> str:
    return page.evaluate("() => JSON.stringify(Object.entries(localStorage))")


def test_typing_into_a_form_when_storage_is_full_raises_nothing(browser) -> None:
    init = refusing("localStorage", "setItem")
    with small_page(browser, DRAFT_FORM, "draft", init=init) as (page, _, errors):
        page.locator("[name=title]").press_sequentially(" and more")
        frame(page)
        assert errors == []


def test_emptying_a_form_when_storage_refuses_to_drop_the_draft_raises_nothing(browser) -> None:
    init = refusing("localStorage", "removeItem")
    with small_page(browser, DRAFT_FORM, "draft", init=init) as (page, _, errors):
        page.fill("[name=title]", "")
        frame(page)
        assert errors == []


def test_a_page_restored_from_cache_with_session_storage_off_raises_nothing(browser) -> None:
    init = refusing("sessionStorage", "removeItem")
    with small_page(browser, DRAFT_FORM, "draft", init=init) as (page, _, errors):
        page.evaluate("() => dispatchEvent(new PageTransitionEvent('pageshow', {persisted: true}))")
        frame(page)
        assert errors == []


def test_a_password_is_never_kept_in_the_stored_draft(browser) -> None:
    with small_page(browser, DRAFT_FORM, "draft") as (page, _, _errors):
        page.fill("[name=secret]", "hunter-two-words")
        page.fill("[name=title]", "A kept title")
        assert "A kept title" in drafts(page)
        assert "hunter-two-words" not in drafts(page)


def test_a_scripts_own_input_event_on_the_form_keeps_the_draft_note(browser) -> None:
    with small_page(browser, DRAFT_FORM, "draft") as (page, _, _errors):
        page.fill("[name=title]", "Typed before the reload")
        reload_page(page, idle=False)
        note = page.locator(".draft-note")
        expect(note).to_be_visible()
        page.evaluate("() => document.querySelector('form').dispatchEvent(new Event('input'))")
        expect(note).to_be_visible()
        page.locator("[name=title]").press_sequentially("!")
        expect(note).to_have_count(0)


def test_discarding_a_draft_does_not_save_the_pages_own_values_as_a_new_one(browser) -> None:
    with small_page(browser, DRAFT_FORM, "draft") as (page, _, _errors):
        page.fill("[name=title]", "Typed before the reload")
        reload_page(page, idle=False)
        page.locator(".draft-note button").click()
        assert page.input_value("[name=title]") == "Old name"
        assert "mtg_draft:" not in drafts(page)


def test_a_submit_the_page_script_handled_keeps_the_draft_for_that_script_to_clear(browser) -> None:
    body = DRAFT_FORM + (
        "<script>document.querySelector('form').addEventListener('submit', e => e.preventDefault())</script>"
    )
    with small_page(browser, body, "draft") as (page, _, _errors):
        page.fill("[name=title]", "Post not yet through")
        page.click("button")
        page.evaluate("() => new Promise(r => setTimeout(r, 0))")
        reload_page(page, idle=False)
        assert page.input_value("[name=title]") == "Post not yet through"


def test_without_field_sizing_a_long_address_still_shows_whole_in_its_copy_box(browser) -> None:
    body = (
        "<div class='copyline'><textarea class='fit' rows='1' readonly>"
        + "https://gateway.example/a/very/long/address/" * 5
        + "</textarea></div>"
    )
    init = (
        "(() => { const real = CSS.supports.bind(CSS);"
        " CSS.supports = (p, v) => p === 'field-sizing' ? false : real(p, v); })()"
    )
    css = "textarea{width:180px;font:16px/20px monospace;overflow:hidden}"
    with small_page(browser, body, "export", css=css, init=init) as (page, _, _errors):
        hidden = page.eval_on_selector("textarea", "t => t.scrollHeight - t.clientHeight")
        assert hidden <= 1


CAPTURE_COPY = """document.execCommand = () => {
  window.__copied = document.querySelector('body > textarea:last-of-type').value; return true;
};"""


def test_copying_a_drawn_value_gives_all_of_it_even_when_the_drawn_text_lost_some(browser) -> None:
    value = "\nfirst rule\nsecond rule"
    body = copy_field("rules", "Rules", value, rows=4)
    with small_page(browser, body, "export", init=CAPTURE_COPY) as (page, _, _errors):
        page.click(".copybtn")
        assert page.evaluate("() => window.__copied") == value


def test_a_refused_clipboard_leaves_the_text_selected_to_copy_by_hand(browser) -> None:
    body = "<textarea id='t' readonly>1 Sol Ring</textarea><button class='copybtn' data-copy='t'>C</button>"
    init = (
        "document.execCommand = () => false;"
        " Object.defineProperty(navigator, 'clipboard', {value: undefined});"
    )
    with small_page(browser, body, "export", init=init) as (page, _, _errors):
        page.click(".copybtn")
        picked = page.eval_on_selector(
            "#t", "t => [document.activeElement === t, t.value.slice(t.selectionStart, t.selectionEnd)]"
        )
        assert picked == [True, "1 Sol Ring"]


def send_form(extra: str = "") -> str:
    return f"<form method='post' action='/send'><button {extra}>Send</button></form>"


def press(page) -> None:
    page.click("button", no_wait_after=True, force=True)


@pytest.mark.parametrize(
    ("attrs", "still_busy_ms", "free_by_ms"),
    [
        pytest.param("", 3_000, 15_000, id="a-plain-button-takes-another-press-within-15s"),
        pytest.param("data-busy-label='Testing…'", 60_000, 300_000, id="a-long-run-is-still-busy-at-60s"),
    ],
)
def test_how_long_a_pressed_button_stays_busy(
    browser, attrs: str, still_busy_ms: int, free_by_ms: int
) -> None:
    with small_page(browser, send_form(attrs), "feedback", clock=True) as (page, posts, _):
        press(page)
        poll(page, lambda: len(posts) == 1)
        page.clock.run_for(still_busy_ms)
        assert page.get_attribute("button", "aria-busy") == "true"
        page.clock.run_for(free_by_ms - still_busy_ms)
        assert page.get_attribute("button", "aria-busy") is None
        assert page.is_enabled("button")
        press(page)
        poll(page, lambda: len(posts) == 2)


def test_a_second_press_of_a_form_still_sending_is_refused(browser) -> None:
    body = send_form() + (
        "<script>window.__stopped = []; addEventListener('submit',"
        " e => window.__stopped.push(e.defaultPrevented))</script>"
    )
    with small_page(browser, body, "feedback") as (page, posts, _):
        press(page)
        poll(page, lambda: len(posts) == 1)
        press(page)
        assert page.evaluate("() => window.__stopped") == [False, True]


def test_a_form_the_page_script_handles_is_never_marked_busy(browser) -> None:
    body = send_form() + (
        "<script>document.querySelector('form').addEventListener('submit', e => e.preventDefault())</script>"
    )
    with small_page(browser, body, "feedback") as (page, _, _errors):
        press(page)
        assert page.get_attribute("button", "aria-busy") is None
        assert page.get_attribute("form", "data-sending") is None


def test_a_page_brought_back_by_back_is_no_longer_sending(browser) -> None:
    with small_page(browser, send_form("data-busy-text='Sending…'"), "feedback") as (page, posts, _):
        press(page)
        poll(page, lambda: len(posts) == 1)
        expect(page.locator("button")).to_be_disabled()
        page.evaluate("() => dispatchEvent(new PageTransitionEvent('pageshow', {persisted: true}))")
        assert page.is_enabled("button")
        assert page.get_attribute("button", "aria-busy") is None
        assert page.inner_text("button") == "Send"
        press(page)
        poll(page, lambda: len(posts) == 2)


def test_a_restored_page_drops_a_theme_the_member_has_since_set_back_to_default(browser) -> None:
    with small_page(browser, "<p>Page</p>", "feedback") as (page, _, _errors):
        page.evaluate(
            "() => { document.documentElement.setAttribute('data-theme', 'dark');"
            " dispatchEvent(new PageTransitionEvent('pageshow', {persisted: true})); }"
        )
        assert page.get_attribute("html", "data-theme") is None


def test_a_button_that_locks_itself_still_posts_its_own_name_and_value(browser) -> None:
    body = send_form("name='choice' value='keep' data-busy-text='Keeping…'")
    with small_page(browser, body, "feedback") as (page, posts, _):
        press(page)
        poll(page, lambda: len(posts) == 1)
        assert posts == ["choice=keep"]
        expect(page.locator("button")).to_be_disabled()


def test_a_button_with_an_icon_says_it_is_busy_in_its_words_and_locks(browser) -> None:
    body = (
        "<form method='post' action='/send'><button data-busy-text='Signing out…'>"
        "<svg width='10' height='10'></svg> <span>Sign out</span></button></form>"
    )
    with small_page(browser, body, "feedback") as (page, _, _errors):
        press(page)
        expect(page.locator("button span")).to_have_text("Signing out…")
        expect(page.locator("button")).to_be_disabled()
        assert page.locator("button svg").count() == 1


def test_a_draft_belongs_to_the_member_who_typed_it(browser) -> None:
    body = (
        "<header class='topbar'><b data-who=''></b></header>"
        "<script>document.querySelector('[data-who]').setAttribute('data-who', location.search.slice(1));"
        "</script>" + DRAFT_FORM
    )
    with small_page(browser, body, "draft", at="/page?ann") as (page, _, _errors):
        page.fill("[name=title]", "Typed by Ann")
        open_page(page, f"{ORIGIN}/page?bob", idle=False)
        assert page.input_value("[name=title]") == "Old name"
        open_page(page, f"{ORIGIN}/page?ann", idle=False)
        assert page.input_value("[name=title]") == "Typed by Ann"
