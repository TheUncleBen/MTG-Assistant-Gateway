from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from .test_scan_browser import _chromium_path
from .waits import history_step, open_page

pytest.importorskip("playwright")

STATIC = Path(__file__).resolve().parents[1] / "src" / "mtg_gateway" / "static"
ORIGIN = "http://layers.test"
OLDER_APP = "{layer() {}}"
NEW_APP = "{backKey() {}, layer(on) { window.__told.push(on); }}"
ENTRY = "() => !!(history.state && history.state.mtglayer)"
OPEN = (
    "(name) => { window.__closed = window.__closed || []; window.__layers = window.__layers || {};"
    " const layer = window.MtgLayers.open({name, close(fromBack) {"
    " window.__closed.push([name, fromBack]); window.MtgLayers.release(layer); }});"
    " window.__layers[name] = layer; }"
)
RELEASE = "(name) => window.MtgLayers.release(window.__layers[name])"
CLOSED = "() => window.__closed || []"
LANDED = "() => !window.MtgLayers.backPending()"
COUNT = (
    "() => { window.__pushes = 0; window.__backs = 0;"
    " const push = history.pushState.bind(history), back = history.back.bind(history);"
    " history.pushState = (...a) => { window.__pushes++; push(...a); };"
    " history.back = () => { window.__backs++; back(); }; }"
)


@pytest.fixture(scope="module")
def browser() -> Iterator:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        try:
            yield b
        finally:
            b.close()


@pytest.fixture
def layers(browser) -> Iterator:
    made: list = []
    errors: list[str] = []

    def start(*, app: str = "", width: int = 390, clock: bool = False):
        ctx = browser.new_context(viewport={"width": width, "height": 800})
        made.append(ctx)
        native = f"window.__told = []; window.MtgNative = {app};" if app else ""
        html = (
            "<!doctype html><meta name='viewport' content='width=device-width'>"
            f"<body class='{'app' if app else ''}'><script>{native}</script>"
            "<script src='/layers.js'></script></body>"
        )

        def serve(route) -> None:
            if route.request.url.endswith("/layers.js"):
                body = (STATIC / "layers.js").read_text()
                route.fulfill(content_type="text/javascript", body=body)
            else:
                route.fulfill(content_type="text/html", body=html)

        ctx.route(f"{ORIGIN}/**", serve)
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        if clock:
            page.clock.install()
        open_page(page, f"{ORIGIN}/page")
        return page

    yield start
    for ctx in made:
        ctx.close()
    assert errors == []


def test_an_older_app_without_a_back_key_keeps_a_history_entry_for_its_layer(layers) -> None:
    page = layers(app=OLDER_APP, width=1280)
    page.evaluate(OPEN, "box")
    assert page.evaluate(ENTRY)
    history_step(page, "() => history.back()")
    assert page.evaluate(CLOSED) == [["box", True]]


def test_the_apps_back_key_is_told_on_only_while_a_layer_is_open(layers) -> None:
    page = layers(app=NEW_APP)
    page.evaluate(OPEN, "sheet")
    page.evaluate(OPEN, "list")
    page.evaluate(RELEASE, "list")
    assert page.evaluate("() => window.__told") == [True, True, True]
    page.evaluate(RELEASE, "sheet")
    assert page.evaluate("() => window.__told") == [True, True, True, False]


def test_an_older_app_that_cannot_be_told_of_layers_still_opens_and_closes_them(layers) -> None:
    page = layers(app="{}")
    page.evaluate(OPEN, "box")
    assert page.evaluate("() => window.MtgLayers.isOpen()")
    page.evaluate("() => window.MtgLayers.release(window.__layers.box, () => { window.__then = 1; })")
    page.wait_for_function("() => window.__then === 1")
    assert not page.evaluate("() => window.MtgLayers.isOpen()")


def test_a_back_that_never_lands_frees_each_waiting_call_only_after_its_own_wait(layers) -> None:
    page = layers(clock=True)
    page.evaluate("() => { history.back = () => {}; window.__ran = []; }")
    page.evaluate(OPEN, "box")
    page.evaluate("() => window.MtgLayers.release(window.__layers.box, () => window.__ran.push('first'))")
    ran = "() => window.__ran"
    gap = 500
    for _ in range(gap // 100):
        page.clock.run_for(100)
    assert page.evaluate(ran) == []
    page.evaluate("() => window.MtgLayers.settled(() => window.__ran.push('second'))")
    waited = gap
    while page.evaluate(ran) == [] and waited < 10_000:
        page.clock.run_for(100)
        waited += 100
    assert page.evaluate(ran) == ["first"], waited
    page.clock.run_for(gap - 100)
    assert page.evaluate(ran) == ["first"]
    page.clock.run_for(200)
    assert page.evaluate(ran) == ["first", "second"]


def test_a_box_the_page_itself_opened_takes_no_history_entry_and_back_key_closes_it(layers) -> None:
    page = layers()
    before = page.evaluate("() => history.length")
    page.evaluate("() => window.MtgLayers.open({name: 'own', entry: false, close() { window.__own = 1; }})")
    assert not page.evaluate(ENTRY)
    assert page.evaluate("() => history.length") == before
    assert page.evaluate("() => window.MtgBackKey()") is True
    assert page.evaluate("() => window.__own") == 1
    page.evaluate(OPEN, "box")
    assert page.evaluate(ENTRY)


def test_a_layer_opened_while_our_back_is_landing_takes_the_entry_once_it_has(layers) -> None:
    page = layers()
    page.evaluate(COUNT)
    page.evaluate(OPEN, "first")
    pushed = page.evaluate(
        "(open) => { window.MtgLayers.release(window.__layers.first);"
        " eval(open)('second'); return window.__pushes; }",
        OPEN,
    )
    assert pushed == 1
    page.wait_for_function(LANDED)
    assert page.evaluate("() => window.__pushes") == 2
    assert page.evaluate(ENTRY)
    history_step(page, "() => history.back()")
    assert page.evaluate(CLOSED) == [["second", True]]


def test_only_the_last_layer_to_close_gives_the_history_entry_back(layers) -> None:
    page = layers()
    page.evaluate(COUNT)
    page.evaluate(OPEN, "sheet")
    page.evaluate(OPEN, "list")
    page.evaluate(RELEASE, "list")
    assert page.evaluate("() => window.__backs") == 0
    assert page.evaluate(ENTRY)
    page.evaluate(RELEASE, "sheet")
    assert page.evaluate("() => window.__backs") == 1


def test_a_page_change_after_a_layer_closes_waits_until_the_entry_is_given_back(layers) -> None:
    page = layers()
    page.evaluate(OPEN, "menu")
    page.evaluate(
        "() => window.MtgLayers.release(window.__layers.menu,"
        " () => { window.__atThen = !!(history.state && history.state.mtglayer); })"
    )
    page.wait_for_function("() => window.__atThen !== undefined")
    assert page.evaluate("() => window.__atThen") is False


def test_a_layer_back_closed_is_told_so_and_one_under_it_takes_the_entry_again(layers) -> None:
    page = layers()
    page.evaluate(OPEN, "sheet")
    page.evaluate(OPEN, "list")
    history_step(page, "() => history.back()")
    assert page.evaluate(CLOSED) == [["list", True]]
    assert page.evaluate(ENTRY)
    history_step(page, "() => history.back()")
    assert page.evaluate(CLOSED) == [["list", True], ["sheet", True]]
    assert not page.evaluate(ENTRY)


def test_with_no_layer_open_the_app_is_told_to_go_back_itself(layers) -> None:
    page = layers(app=NEW_APP)
    assert page.evaluate("() => window.MtgBackKey()") is False
    page.evaluate(OPEN, "box")
    assert page.evaluate("() => window.MtgBackKey()") is True
    assert page.evaluate("() => window.MtgBackKey()") is False


def test_our_own_back_still_reads_as_ours_to_the_pages_popstate_handlers(layers) -> None:
    page = layers()
    page.evaluate(
        "() => addEventListener('popstate', () => { window.__ours = window.MtgLayers.backPending(); })"
    )
    page.evaluate(OPEN, "menu")
    history_step(page, "() => window.MtgLayers.release(window.__layers.menu)")
    assert page.evaluate("() => window.__ours") is True


def test_the_headers_search_box_named_as_the_exception_does_not_count_as_open(layers) -> None:
    page = layers()
    page.evaluate(OPEN, "sitesearch")
    assert not page.evaluate("() => window.MtgLayers.isOpen('sitesearch')")
    page.evaluate(OPEN, "menu")
    assert page.evaluate("() => window.MtgLayers.isOpen('sitesearch')")
