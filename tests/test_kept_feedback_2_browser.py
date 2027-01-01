from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from mtg_gateway import theme

from .test_box_browser import _exe
from .test_suggest_browser import Server
from .waits import open_page, redrawn, settled

pytest.importorskip("playwright")


class KitServer(Server):
    def __init__(self, tmp_path: Path):
        super().__init__(tmp_path)
        self.pages: dict[str, tuple[str, str]] = {}
        self.files: dict[str, tuple[str, str]] = {}

        async def file(request: Request) -> Response:
            text, kind = self.files[request.path_params["name"]]
            return Response(text, media_type=kind)

        async def page(request: Request) -> Response:
            body, head = self.pages[request.path_params["name"]]
            return theme.render("Kit", body, site="MTG Gateway", signed_in=True, csrf="x", head_extra=head)

        async def gone(_request: Request) -> Response:
            return RedirectResponse("/signed-out", status_code=302)

        self.app.router.routes.insert(0, Route("/kept-file/{name}", file))
        self.app.router.routes.insert(0, Route("/kept-gone", gone))
        self.app.router.routes.insert(0, Route("/kept/{name}", page))

    def add_page(self, name: str, body: str, *, css: str = "", js: str = "", head: str = "") -> str:
        if css:
            self.files[f"{name}.css"] = (css, "text/css")
            head += f"<link rel='stylesheet' href='/kept-file/{name}.css'>"
        if js:
            self.files[f"{name}.js"] = (js, "text/javascript")
            head += f"<script src='/kept-file/{name}.js' defer></script>"
        self.pages[name] = (body, head)
        return f"{self.base}/kept/{name}"


@pytest.fixture(scope="module")
def kit(tmp_path_factory: pytest.TempPathFactory) -> Iterator[KitServer]:
    s = KitServer(tmp_path_factory.mktemp("kit"))
    s.start()
    try:
        yield s
    finally:
        s.stop()


@pytest.fixture(scope="module")
def chrome() -> Iterator:
    from playwright.sync_api import sync_playwright

    exe = _exe()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        yield browser
        browser.close()


@contextmanager
def tab(chrome, kit: KitServer, width: int = 1280, sid: str = "", **kw) -> Iterator:
    ctx = chrome.new_context(viewport={"width": width, "height": 800}, service_workers="block", **kw)
    sid = sid or kit.sign_in()
    ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": kit.base}])
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    try:
        yield page, errors
    finally:
        ctx.close()


BOXES = """sel => [...document.querySelectorAll(sel)].map(e => {
  const r = e.getBoundingClientRect();
  return {x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), b: Math.round(r.bottom)};
})"""

ROW_CSS = """
.kit { display: flex; flex-wrap: wrap; gap: 8px; margin: 0 0 24px; }
.kit .btn { margin: 0; }
.w100 { display: inline-block; width: 100px; }
.w420 { width: 420px; }
.w600 { width: 600px; }
.w280 { width: 280px; }
.low { align-items: flex-end; }
.tall { display: inline-block; height: 90px; width: 100px; }
.whole { flex: 0 0 100%; }
.narrow { column-count: 3; column-gap: 8px; width: 286px; }
.roomy { column-count: 2; column-gap: 8px; width: 608px; }
.phead > .acts.acts { flex: 0 1 300px; }
.phead { width: 600px; }
.phead h1 { width: 270px; }
"""


def buttons(n: int) -> str:
    return "".join(
        f"<button type='button' class='btn'><span class='w100'>b{i}</span></button>" for i in range(n)
    )


def row(ident: str, size: str, inner: str) -> str:
    return f"<div id='{ident}' data-even-rows class='kit {size}'>{inner}</div>"


def lines_of(page, sel: str) -> list[int]:
    tops: dict[int, int] = {}
    for box in page.evaluate(BOXES, sel):
        tops[box["y"]] = tops.get(box["y"], 0) + 1
    return [tops[y] for y in sorted(tops)]


ROWS = (
    row("whole", "w420", "<div class='whole'><span class='w100'>size</span></div>" + buttons(4))
    + row(
        "mixed",
        "w600 low",
        "<div><span class='tall'>field</span></div><button type='button' class='btn'>Go</button>",
    )
    + row("six", "w600", buttons(6))
    + row("five", "w600", buttons(5))
    + row("odd", "w280", buttons(5))
    + "<div class='ui-head phead'><h1>Heading</h1><div class='acts'>"
    + buttons(4)
    + "</div></div>"
)


@pytest.fixture(scope="module")
def rows(chrome, kit: KitServer) -> Iterator:
    url = kit.add_page("rows", ROWS, css=ROW_CSS)
    with tab(chrome, kit) as (page, errors):
        open_page(page, url)
        redrawn(page)
        settled(page)
        yield page
        assert errors == []


def test_a_piece_given_a_whole_line_keeps_it_and_is_not_counted_among_the_columns(rows) -> None:
    whole = rows.evaluate(BOXES, "#whole > .whole")[0]
    assert whole["w"] == 420
    assert lines_of(rows, "#whole > .btn") == [2, 2]


def test_controls_of_unlike_height_on_one_line_are_not_taken_for_two_lines(rows) -> None:
    boxes = rows.evaluate(BOXES, "#mixed > *")
    assert boxes[0]["y"] != boxes[1]["y"]
    assert boxes[0]["b"] == boxes[1]["b"]
    assert sum(b["w"] for b in boxes) < 400


@pytest.mark.parametrize(("ident", "expected"), [("six", [3, 3]), ("five", [3, 2])])
def test_wrapped_buttons_are_shared_out_evenly_over_as_few_lines_as_hold_them(rows, ident, expected) -> None:
    assert lines_of(rows, f"#{ident} > .btn") == expected


def test_a_button_left_alone_on_the_last_line_takes_the_whole_line(rows) -> None:
    assert lines_of(rows, "#odd > .btn") == [2, 2, 1]
    assert rows.evaluate(BOXES, "#odd > .btn")[-1]["w"] == 280


def test_page_head_actions_that_wrap_are_shared_out_over_the_whole_head_line(rows) -> None:
    head = rows.evaluate(BOXES, ".phead")[0]
    acts = rows.evaluate(BOXES, ".phead > .acts")[0]
    title = rows.evaluate(BOXES, ".phead > h1")[0]
    assert acts["y"] >= title["b"] and acts["w"] == head["w"]
    assert lines_of(rows, ".phead > .acts > .btn") == [4]


def test_a_button_in_a_column_narrower_than_its_words_takes_the_whole_row(chrome, kit: KitServer) -> None:
    add = "<button type='button' class='btn addcat'>+ Add category</button>"
    stack = "<div></div>"
    body = f"<div class='deckview narrow'>{stack}{add}</div><div class='deckview roomy'>{stack}{add}</div>"
    url = kit.add_page("addcat", body, css=ROW_CSS, head=theme.stylesheet_link("deck.css"))
    with tab(chrome, kit) as (page, errors):
        open_page(page, url)
        redrawn(page)
        settled(page)
        narrow, roomy = page.evaluate(BOXES, ".addcat")
        assert narrow["w"] == 286
        assert roomy["w"] == 300
        assert errors == []


LATE_ROWS = """
var buttons = "<button type='button' class='btn'><span class='w100'>b</span></button>".repeat(5);
function add(id) {
  var row = document.createElement("div");
  row.id = id;
  row.className = "kit w280";
  row.setAttribute("data-even-rows", "");
  row.innerHTML = buttons;
  document.getElementById("main").appendChild(row);
}
document.addEventListener("DOMContentLoaded", function () { add("ready"); });
window.addEventListener("load", function () { add("loaded"); });
"""


def test_a_row_a_later_script_adds_is_evened_like_the_rest(chrome, kit: KitServer) -> None:
    url = kit.add_page("laterows", "<p>rows</p>", css=ROW_CSS, js=LATE_ROWS)
    with tab(chrome, kit) as (page, errors):
        open_page(page, url)
        redrawn(page)
        assert lines_of(page, "#ready > .btn") == [2, 2, 1]
        assert page.evaluate(BOXES, "#ready > .btn")[-1]["w"] == 280
        assert lines_of(page, "#loaded > .btn") == [2, 2, 1]
        assert page.evaluate(BOXES, "#loaded > .btn")[-1]["w"] == 280
        assert errors == []


NOTICES = (
    "<p class='notice' role='status' id='plain'>Saved.</p>"
    "<p class='notice' role='status' id='own-close'>Saved.<button type='button' class='close'></button></p>"
    "<p class='notice' role='status' id='own-nx'>Saved.<a class='nx' href='/'>x</a></p>"
    "<div class='notice' role='status' id='own-form'>Saved.<form class='nx' action='/'></form></div>"
    "<p class='notice' role='status' id='own-data'>Saved.<span><a data-dismiss href='/'>Undo</a></span></p>"
)

CROSS = "getComputedStyle(document.querySelector('#plain > .close'), '::before').content"
ADDED = "id => document.querySelectorAll('#' + id + ' > button.close.icon-only').length"


def test_only_a_notice_without_a_close_of_its_own_is_given_one_and_keeps_its_words(
    chrome, kit: KitServer
) -> None:
    url = kit.add_page("notices", NOTICES)
    with tab(chrome, kit) as (page, errors):
        open_page(page, url + "?ok=1")
        assert page.evaluate(ADDED, "plain") == 1
        for ident in ("own-close", "own-nx", "own-form", "own-data"):
            assert page.evaluate(ADDED, ident) == 0, ident
        assert page.locator("#plain").text_content() == "Saved."
        drawn = page.evaluate(
            "getComputedStyle(document.querySelector('#plain > .close'), '::before').content"
        )
        assert "\u00d7" in drawn
        assert errors == []


LINK = "<a id='go' href='/kept/elsewhere'>Elsewhere</a>"
CLICK = """taken => new Promise(done => {
  const take = e => e.preventDefault();
  if (taken) window.addEventListener("click", take);
  document.getElementById("go").click();
  window.removeEventListener("click", take);
  setTimeout(() => done(document.documentElement.classList.contains("navigating")), 20);
})"""
BUSY_BAR = "() => document.documentElement.classList.contains('navigating')"


def test_a_click_a_page_script_takes_over_afterwards_shows_no_loading_bar(chrome, kit: KitServer) -> None:
    url = kit.add_page("click", LINK)
    with tab(chrome, kit) as (page, errors):
        open_page(page, url)
        page.route("**/kept/elsewhere", lambda r: None)
        assert page.evaluate(CLICK, True) is False
        assert page.evaluate(CLICK, False) is True
        assert errors == []


def test_a_page_brought_back_from_memory_shows_no_loading_bar(chrome, kit: KitServer) -> None:
    url = kit.add_page("back", "<p>kept</p>")
    with tab(chrome, kit) as (page, errors):
        open_page(page, url)
        page.evaluate("window.MtgNavStart()")
        assert page.evaluate(BUSY_BAR)
        page.evaluate("window.dispatchEvent(new PageTransitionEvent('pageshow', {persisted: true}))")
        assert not page.evaluate(BUSY_BAR)
        assert errors == []


def test_a_late_page_that_cannot_be_asked_about_gets_a_button_that_loads_it(chrome, kit: KitServer) -> None:
    body = (
        "<div class='late' data-late='/late/kept' data-href='/kept/done'>"
        "<p class='late-note'>Still reading.</p></div>"
    )
    url = kit.add_page("late", body)
    kit.add_page("done", "<p id='done'>Finished page</p>")
    with tab(chrome, kit) as (page, errors):
        page.clock.install()
        asked: list[str] = []
        page.route("**/late/kept", lambda r: (asked.append(r.request.url), r.abort()))
        page.goto(url, wait_until="domcontentloaded")
        link = page.locator(".late a.btn")
        for _ in range(10):
            if link.count():
                break
            page.clock.run_for(2000)
        link.click()
        page.locator("#done").wait_for(timeout=5000)
        assert asked
        assert errors == []


def test_a_late_page_waits_until_the_gateway_says_it_is_read(chrome, kit: KitServer) -> None:
    body = "<div data-late='/late/slow' data-href='/kept/read'><p class='late-note'>Reading.</p></div>"
    url = kit.add_page("slow", body)
    kit.add_page("read", "<p id='done'>Finished page</p>")
    with tab(chrome, kit) as (page, errors):
        asked: list[str] = []

        def answer(route) -> None:
            asked.append(route.request.url)
            route.fulfill(status=202 if len(asked) < 3 else 200, json={})

        page.route("**/late/slow", answer)
        page.goto(url, wait_until="domcontentloaded")
        page.locator("#done").wait_for(timeout=5000)
        assert len(asked) == 3 and errors == []
