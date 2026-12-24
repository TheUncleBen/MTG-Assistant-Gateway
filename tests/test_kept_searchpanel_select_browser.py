from __future__ import annotations

import mimetypes
from collections.abc import Callable, Iterator
from typing import Any
from urllib.parse import urlsplit

import pytest

from mtg_gateway import searchpanel, theme

from .test_cardsearch_browser import _chromium
from .waits import frame, open_page, quiet, settled

pytest.importorskip("playwright")

BASE = "http://app.test"
PHONE = {"viewport": {"width": 390, "height": 800}, "has_touch": True, "is_mobile": True}
WIDE = {"viewport": {"width": 1280, "height": 800}}


@pytest.fixture(scope="module")
def browser() -> Iterator[Any]:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        yield b
        b.close()


def document(body: str, scripts: tuple[str, ...] = ()) -> str:
    head = "".join(f"<script src='/static/{s}' defer></script>" for s in scripts)
    page = theme.render("Page", body, site="Gateway", signed_in=True, csrf="ab12", head_extra=head)
    return bytes(page.body).decode()


@pytest.fixture
def visit(browser: Any) -> Iterator[Callable[..., Any]]:
    contexts = []

    def go(
        body: str,
        *,
        scripts: tuple[str, ...] = (),
        how: dict[str, Any] = PHONE,
        api: Callable[[Any], dict[str, Any] | None] | None = None,
        before: str = "",
        clock: bool = False,
    ) -> Any:
        html = document(body, scripts)
        ctx = browser.new_context(**how)
        contexts.append(ctx)
        asked: list[tuple[str, str, Any]] = []
        errors: list[str] = []

        def serve(route: Any) -> None:
            req = route.request
            path = urlsplit(req.url).path
            if path.startswith("/static/"):
                name = path[len("/static/") :]
                if name in theme.STYLESHEETS:
                    route.fulfill(content_type="text/css", body=theme.STYLESHEETS[name]())
                    return
                file = theme.STATIC_DIR / name
                if file.is_file():
                    kind = mimetypes.guess_type(name)[0] or "application/octet-stream"
                    route.fulfill(content_type=kind, body=file.read_bytes())
                    return
            if path in ("/p", "/prev", "/cleared"):
                route.fulfill(content_type="text/html; charset=utf-8", body=html)
                return
            asked.append((req.method, req.url, req.post_data_json if req.method == "POST" else None))
            answer = api(req) if api else None
            if answer is None:
                route.fulfill(status=404, content_type="application/json", body="{}")
            else:
                route.fulfill(json=answer)

        ctx.route(f"{BASE}/**", serve)
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        if before:
            page.add_init_script(before)
        if clock:
            page.clock.install()
        open_page(page, f"{BASE}/prev")
        asked.clear()
        open_page(page, f"{BASE}/p", idle=False)
        page.asked, page.errors = asked, errors
        return page

    yield go
    for ctx in contexts:
        ctx.close()


SHOW = "<button type='button' class='btn-primary sp-show'>Show</button>"
CLEAR = "<a class='btn btn-plain sp-clear' href='/cleared'>Clear filters</a>"
TICKED = "<label class='tog'><input type='checkbox' name='mine' value='1' checked><span>Mine</span></label>"
PICK = searchpanel.pick_group(
    label="Rarity", name="r", options=[("c", "Common"), ("r", "Rare")], chosen=[], none_text="Any"
)


def panel(
    inner: str = TICKED,
    *,
    show: str = SHOW,
    clear: str = CLEAR,
    outside: str = "",
    attrs: str = "",
) -> str:
    sheet = searchpanel.filters_sheet(inner, show_html=show, clear_html=clear, size=False)
    return (
        f"{outside}<form class='spanel' action='/p' method='get'{attrs}>"
        f"<button type='button' class='btn fbtn sp-open'>Filters <span class='n'></span></button>"
        f"{sheet}</form>"
    )


JS = ("searchpanel.js",)


def open_sheet(page: Any) -> None:
    page.locator(".sp-open").tap()
    page.locator("#sp-filters.open").wait_for()
    quiet(page)


def closed(page: Any) -> None:
    page.wait_for_function("() => !document.querySelector('#sp-filters.open')")
    quiet(page)


FOCUS = "() => document.activeElement.id || document.activeElement.className"


def test_what_follows_a_closed_sheet_waits_until_its_history_entry_is_given_back(visit) -> None:
    page = visit(panel(), scripts=JS)
    open_sheet(page)
    assert page.evaluate("() => !!history.state.mtglayer")
    page.evaluate(
        "() => window.MtgSearchPanel.closeSheet("
        "() => { window.__then = !!(history.state && history.state.mtglayer); })"
    )
    page.wait_for_function("() => window.__then !== undefined")
    assert page.evaluate("() => window.__then") is False


def test_closing_the_sheet_leaves_inert_what_was_inert_before_it_opened(visit) -> None:
    body = panel(outside="<div id='was' inert>off</div><div id='live'>on</div>")
    page = visit(body, scripts=JS)
    open_sheet(page)
    assert page.evaluate("() => document.getElementById('live').inert")
    page.keyboard.press("Escape")
    closed(page)
    assert page.evaluate("() => [was.inert, live.inert]") == [True, False]


def test_tab_wraps_at_the_last_control_one_can_reach_not_at_one_in_a_closed_fold(visit) -> None:
    fold = "<details><summary id='sum'>More</summary><input type='text' name='deep'></details>"
    page = visit(panel(show=SHOW + fold, clear=""), scripts=JS)
    open_sheet(page)
    page.locator("#sum").focus()
    page.keyboard.press("Tab")
    assert page.evaluate(FOCUS) == "close"


def test_wider_than_a_phone_no_sheet_opens_over_the_page(visit) -> None:
    drawn = (
        "() => [document.querySelectorAll('.sp-scrim').length, document.querySelectorAll('[inert]').length]"
    )
    phone = visit(panel(outside="<p>x</p>"), scripts=JS)
    phone.evaluate("() => window.MtgSearchPanel.openSheet()")
    assert phone.evaluate(drawn)[0] == 1
    wide = visit(panel(outside="<p>x</p>"), scripts=JS, how=WIDE)
    wide.evaluate("() => window.MtgSearchPanel.openSheet()")
    assert wide.evaluate(drawn) == [0, 0]


LINK_UNDER = (
    "<a id='under' href='#hit' style='position:fixed;left:0;top:0;width:100%;height:120px;z-index:1'>go</a>"
)
COUNT_HITS = (
    "() => { window.__hits = 0; document.getElementById('under')"
    ".addEventListener('click', e => { e.preventDefault(); window.__hits++; }); }"
)


def test_a_tap_on_the_backdrop_closes_the_sheet_and_never_reaches_the_page_under_it(visit) -> None:
    page = visit(panel("", outside=LINK_UNDER), scripts=JS)
    page.evaluate(COUNT_HITS)
    open_sheet(page)
    page.touchscreen.tap(195, 60)
    closed(page)
    frame(page)
    assert page.evaluate("() => window.__hits") == 0
    page.touchscreen.tap(195, 60)
    page.wait_for_function("() => window.__hits === 1")


def test_a_sheet_opened_by_finger_rings_no_button_and_one_opened_by_key_starts_on_close(visit) -> None:
    finger = visit(panel(), scripts=JS)
    open_sheet(finger)
    assert finger.evaluate(FOCUS) == "sp-filters"
    keys = visit(panel(), scripts=JS)
    keys.locator(".sp-open").focus()
    keys.keyboard.press("Enter")
    keys.locator("#sp-filters.open").wait_for()
    assert keys.evaluate(FOCUS) == "close"


def test_back_closing_the_sheet_puts_its_filtered_address_on_the_entry_it_lands_on(visit) -> None:
    page = visit(panel(), scripts=JS)
    open_sheet(page)
    page.evaluate("() => { window.__same = 1; window.MtgSearchPanel.address('/p?q=sol'); }")
    page.evaluate("() => history.back()")
    closed(page)
    assert page.url == f"{BASE}/p?q=sol"
    assert page.evaluate("() => [window.__same, history.state && history.state.mtglayer]") == [1, None]


def test_an_address_kept_for_a_slow_landing_is_never_put_on_a_later_one(visit) -> None:
    page = visit(panel(), scripts=JS, clock=True)
    open_sheet(page)
    page.evaluate(
        "() => { window.__back = history.back.bind(history); history.back = () => {};"
        " window.MtgSearchPanel.address('/p?first=1'); window.MtgSearchPanel.closeSheet(); }"
    )
    page.clock.run_for(1600)
    page.evaluate("() => { history.back = window.__back; history.back(); }")
    page.wait_for_function("() => !(history.state && history.state.mtglayer)")
    page.wait_for_function("() => location.search === '?first=1'")
    page.clock.run_for(100)
    page.evaluate("() => window.MtgSearchPanel.address('/p?second=2')")
    page.locator(".sp-open").tap()
    page.locator("#sp-filters.open").wait_for()
    page.evaluate("() => window.MtgSearchPanel.closeSheet(() => { window.__done = 1; })")
    page.wait_for_function("() => window.__done === 1")
    page.clock.run_for(100)
    assert urlsplit(page.url).query == "second=2"


def test_the_layers_own_step_back_is_not_taken_for_a_back_press_and_redraws_nothing(visit) -> None:
    page = visit(panel(PICK), scripts=JS)
    page.evaluate(
        "() => { window.__draws = 0; window.MtgSearchPanel.onAddress(() => window.__draws++);"
        " document.querySelector('.sp-filters').style.display = 'block'; }"
    )
    page.locator("summary.pickm-btn").tap()
    page.wait_for_function("() => history.state && history.state.mtglayer")
    page.evaluate("() => window.MtgSearchPanel.address('/p?r=c')")
    page.keyboard.press("Escape")
    page.wait_for_function("() => !(history.state && history.state.mtglayer)")
    quiet(page)
    assert page.evaluate("() => window.__draws") == 0
    page.evaluate("() => { history.pushState(null, '', '/p?z=1'); window.MtgSearchPanel.showing(); }")
    page.evaluate("() => history.back()")
    page.wait_for_function("() => window.__draws === 1")


def test_clear_filters_gives_the_sheets_history_entry_back_before_it_follows_the_link(visit) -> None:
    page = visit(panel(), scripts=JS)
    open_sheet(page)
    page.evaluate(
        "() => { const back = history.back.bind(history); history.back = () => setTimeout(back, 300); }"
    )
    page.locator("#sp-filters a.sp-clear").tap()
    page.wait_for_url(f"{BASE}/cleared")
    page.wait_for_load_state("load")
    page.go_back()
    page.wait_for_url(f"{BASE}/p")
    page.go_back()
    page.wait_for_url(f"{BASE}/prev", timeout=3000)


SORTS = (
    "<label>Sort <select name='s' id='s'><option value='a'>Name</option>"
    "<option value='b'>Price</option></select></label>"
)


def test_while_a_themed_list_is_open_the_sheets_tab_trap_takes_no_key_from_it(visit) -> None:
    page = visit(panel(SORTS, clear=""), scripts=JS)
    open_sheet(page)
    page.locator("#sp-filters .sp-show").focus()
    page.keyboard.press("Tab")
    assert page.evaluate(FOCUS) == "close"
    page.locator("#sp-filters .sp-show").focus()
    page.locator("#s-btn").dispatch_event("click")
    page.locator(".msel-list").wait_for()
    page.keyboard.press("Tab")
    assert page.evaluate("() => !!document.activeElement.closest('.msel-list')"), page.evaluate(FOCUS)


def test_escape_closes_the_sheet_wherever_the_focus_is(visit) -> None:
    page = visit(panel(), scripts=JS)
    open_sheet(page)
    page.evaluate("() => document.activeElement.blur()")
    assert page.evaluate("() => document.activeElement === document.body")
    page.keyboard.press("Escape")
    closed(page)


def test_only_a_drop_down_sends_the_search_text_boxes_and_colour_buttons_wait(visit) -> None:
    inner = (
        "<label class='tog'><input type='checkbox' name='c' value='W' id='white'><span>White</span></label>"
        "<input type='text' name='q' id='q'>" + SORTS + PICK
    )
    page = visit(panel(inner, attrs=" data-apply='submit'"), scripts=JS, how=WIDE)
    page.evaluate(
        "() => { window.__sent = 0; document.querySelector('form.spanel')"
        ".addEventListener('submit', e => { e.preventDefault(); window.__sent++; }); }"
    )
    page.evaluate(
        "() => { white.click(); q.value = 'sol'; q.dispatchEvent(new Event('change', {bubbles: true})); }"
    )
    assert page.evaluate("() => window.__sent") == 0
    page.evaluate("() => { s.value = 'b'; s.dispatchEvent(new Event('change', {bubbles: true})); }")
    assert page.evaluate("() => window.__sent") == 1
    page.evaluate("() => document.querySelector('.pickm input').click()")
    assert page.evaluate("() => window.__sent") == 2


OPTIONS = "".join(f"<option value='{v}'>{v.title()}</option>" for v in ("alpha", "beta", "gamma"))
PLAIN = f"<p><label for='b'>Pick</label> <select id='b' name='b'>{OPTIONS}</select></p><input id='other'>"


def open_list(page: Any, *, tap: bool = False) -> None:
    button = page.locator("#b-btn")
    button.tap() if tap else button.click()
    page.locator(".msel-list").wait_for()


def test_a_select_marked_native_keeps_the_browsers_own_control(visit) -> None:
    page = visit(PLAIN, how=WIDE)
    page.evaluate(
        "h => document.querySelector('main').insertAdjacentHTML('beforeend', h)",
        f"<select id='a' data-native>{OPTIONS}</select><select id='c'>{OPTIONS}</select>",
    )
    page.locator("#c-btn").wait_for()
    assert page.locator("#a-btn").count() == 0


def test_a_select_inside_its_label_is_named_by_the_labels_words_not_its_options(visit) -> None:
    page = visit(f"<label>Format <select id='f'>{OPTIONS}</select></label>", how=WIDE)
    assert page.locator("#f-btn").get_attribute("aria-label") == "Format"


def test_the_list_closes_when_the_focus_leaves_its_button(visit) -> None:
    page = visit(PLAIN, how=WIDE)
    open_list(page)
    page.locator("#other").focus()
    page.locator(".msel-list").wait_for(state="detached", timeout=3000)


@pytest.mark.parametrize("spare", [0, 40], ids=["field-low-on-the-page", "field-lower-still"])
def test_the_bottom_sheet_scrolls_the_field_wholly_above_where_it_comes_to_rest(visit, spare: int) -> None:
    body = (
        f"<div style='height:{560 + spare}px'></div>"
        f"<div class='field'><label for='b'>Pick</label><select id='b'>{OPTIONS * 4}</select></div>"
        "<div style='height:900px'></div>"
    )
    page = visit(body)
    open_list(page, tap=True)
    settled(page)
    under = page.evaluate(
        "() => document.getElementById('b-btn').getBoundingClientRect().bottom"
        " - document.querySelector('.msel-list').getBoundingClientRect().top"
    )
    assert under <= 0.5, under


def test_a_tap_on_a_lists_backdrop_never_falls_through_to_the_page(visit) -> None:
    page = visit(LINK_UNDER + "<div style='height:200px'></div>" + PLAIN)
    page.evaluate(COUNT_HITS)
    open_list(page, tap=True)
    page.touchscreen.tap(195, 60)
    page.locator(".msel-list").wait_for(state="detached")
    quiet(page)
    frame(page)
    assert page.evaluate("() => window.__hits") == 0


def test_the_phones_back_closes_an_open_list_and_stays_on_the_page(visit) -> None:
    page = visit(PLAIN)
    open_list(page, tap=True)
    page.evaluate("() => history.back()")
    page.locator(".msel-list").wait_for(state="detached", timeout=3000)
    assert page.url == f"{BASE}/p"


def test_pressing_in_the_list_leaves_the_focus_on_its_button(visit) -> None:
    page = visit(PLAIN, how=WIDE)
    open_list(page)
    page.locator(".msel-list [role=option]").nth(1).hover()
    page.mouse.down()
    assert page.evaluate("() => document.activeElement.id") == "b-btn"
    page.mouse.up()
    assert page.locator("#b").input_value() == "beta"


def test_a_value_the_change_handler_sets_back_is_the_one_the_button_shows(visit) -> None:
    page = visit(PLAIN, how=WIDE)
    page.evaluate("() => b.addEventListener('change', () => { b.value = 'alpha'; })")
    open_list(page)
    page.locator(".msel-list [role=option]").nth(2).click()
    assert page.locator("#b-btn").inner_text().strip() == "Alpha"


def test_only_a_scroll_that_moved_the_button_closes_the_list(visit) -> None:
    page = visit(PLAIN + "<div style='height:2000px'></div>", how=WIDE)
    open_list(page)
    page.evaluate("() => document.dispatchEvent(new Event('scroll'))")
    frame(page)
    assert page.locator(".msel-list").count() == 1
    page.evaluate("() => window.scrollBy(0, 60)")
    page.locator(".msel-list").wait_for(state="detached", timeout=3000)
