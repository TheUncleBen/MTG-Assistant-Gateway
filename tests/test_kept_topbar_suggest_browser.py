from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager

import pytest

from .test_scan_browser import _chromium_path
from .test_suggest_browser import Server
from .waits import frame, open_page, poll

pytest.importorskip("playwright")

PAGE = (
    "<!doctype html><html lang='en' class='preload'><head><meta charset='utf-8'>"
    "<meta name='viewport' content='width=device-width,initial-scale=1'>"
    "<link rel='stylesheet' href='/static/site.css'><style>{style}</style>"
    "<script src='/static/topbar.js' defer></script>{scripts}</head>"
    "<body class='{cls}'>{body}</body></html>"
)

ROWS_JS = """([sel, word]) => {
  const out = [];
  const walk = document.createTreeWalker(document.querySelector(sel), NodeFilter.SHOW_TEXT);
  let text = '', nodes = [];
  for (let t = walk.nextNode(); t; t = walk.nextNode()) { nodes.push([t, text.length]); text += t.nodeValue; }
  const at = text.indexOf(word);
  for (let i = at; i < at + word.length; i++) {
    const [node, start] = nodes.filter(n => n[1] <= i).pop();
    const r = document.createRange();
    r.setStart(node, i - start); r.setEnd(node, i - start + 1);
    const box = [...r.getClientRects()].filter(b => b.width > 0).pop();
    if (box && !out.some(top => Math.abs(top - box.top) < box.height / 2)) out.push(box.top);
  }
  return out.length;
}"""


@pytest.fixture(scope="module")
def server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Server]:
    s = Server(tmp_path_factory.mktemp("kept"))
    s.start()
    try:
        yield s
    finally:
        s.stop()


@pytest.fixture(scope="module")
def chromium() -> Iterator[object]:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        yield browser
        browser.close()


@contextmanager
def made_page(
    chromium,
    server: Server,
    body: str,
    *,
    style: str = "",
    cls: str = "",
    scripts: str = "",
    width: int = 1000,
    height: int = 700,
    phone: bool = False,
    motion: str = "reduce",
) -> Iterator[object]:
    ctx = chromium.new_context(
        viewport={"width": width, "height": height},
        has_touch=phone,
        is_mobile=phone,
        reduced_motion=motion,
    )
    try:
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        html = PAGE.format(style=style, cls=cls, scripts=scripts, body=body)
        url = f"{server.base}/kept-page"
        page.route(url, lambda route: route.fulfill(status=200, content_type="text/html", body=html))
        open_page(page, url, idle=False)
        frame(page)
        yield page
        assert not errors, errors
    finally:
        ctx.close()


def rows_of(page, sel: str, word: str) -> int:
    return page.evaluate(ROWS_JS, [sel, word])


SUGGEST = "<script src='/static/suggest.js' defer></script>"
ANSWERS = {"so": ["Soltalon Keeper", "Sol Talisman"], "sol": ["Soltalon Keeper"], "sol ring": ["Sol Ring"]}


@contextmanager
def suggest_page(chromium, server: Server, attrs: str, held: str) -> Iterator[tuple[object, list]]:
    body = f"<form id='f' action='/kept-sent' method='get'><input id='q' name='q' {attrs}></form>"
    waiting: list = []
    with made_page(chromium, server, body, scripts=SUGGEST) as page:

        def names(route) -> None:
            q = route.request.url.split("q=")[-1].replace("%20", " ")
            answer = json.dumps({"names": ANSWERS.get(q, []), "complete": False})
            if q == held:
                waiting.append((route, answer))
            else:
                route.fulfill(status=200, content_type="application/json", body=answer)

        page.route("**/kept-names?q=*", names)
        page.route("**/api/decks/names", lambda r: r.fulfill(status=200, body='{"ok":true,"decks":[]}'))
        page.route("**/scan/api/peek?*", lambda r: r.fulfill(status=200, body='{"cards":[]}'))
        page.route("**/kept-{sent,card}*", lambda r: r.fulfill(status=204))
        page.route("**/search?*", lambda r: r.fulfill(status=204))
        page.evaluate(
            "() => { window.sent = []; document.getElementById('f').addEventListener('submit', e => {"
            " e.preventDefault(); window.sent.push(document.getElementById('q').value); }); }"
        )
        yield page, waiting


def release(page, waiting: list) -> None:
    poll(page, lambda: bool(waiting))
    route, answer = waiting.pop()
    with page.expect_response(route.request.url):
        route.fulfill(status=200, content_type="application/json", body=answer)
    frame(page)


def test_enter_with_no_list_open_submits_the_form_as_usual(chromium, server: Server) -> None:
    attrs = "data-suggest data-suggest-src='/kept-names?q=' data-suggest-submit"
    with suggest_page(chromium, server, attrs, "never") as (page, _):
        page.locator("#q").fill("s")
        assert page.locator("#q-list").is_hidden()
        page.locator("#q").press("Enter")
        assert page.evaluate("() => window.sent") == ["s"]


def test_enter_over_an_older_list_takes_the_first_row_of_the_answer_on_its_way(
    chromium, server: Server
) -> None:
    attrs = "data-suggest data-suggest-src='/kept-names?q=' data-suggest-submit"
    with suggest_page(chromium, server, attrs, "sol ring") as (page, waiting):
        page.locator("#q").press_sequentially("sol")
        page.locator("#q-list [data-name='Soltalon Keeper']").wait_for()
        page.locator("#q").press_sequentially(" ring")
        page.locator("#q").press("Enter")
        assert page.evaluate("() => window.sent") == []
        release(page, waiting)
        assert page.evaluate("() => window.sent") == ["Sol Ring"]


def test_the_top_bar_decides_an_enter_over_an_older_list_only_once_the_answer_is_in(
    chromium, server: Server
) -> None:
    attrs = "data-suggest data-suggest-src='/kept-names?q=' data-suggest-site='/kept-card?name='"
    with suggest_page(chromium, server, attrs, "sol ring") as (page, waiting):
        gone: list[str] = []
        page.on("request", lambda r: gone.append(r.url) if r.is_navigation_request() else None)
        page.locator("#q").press_sequentially("sol")
        page.locator("#q-list [data-name='Soltalon Keeper']").wait_for()
        page.locator("#q").press_sequentially(" ring")
        page.locator("#q").press("Enter")
        frame(page)
        assert page.evaluate("() => window.sent") == [] and gone == []
        with page.expect_request("**/kept-card?*"):
            release(page, waiting)
        assert [u.split("/", 3)[3] for u in gone] == ["kept-card?name=Sol%20Ring"]
        assert page.evaluate("() => window.sent") == []


LINES_JS = """el => {
  const out = [], walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  for (let t = walk.nextNode(); t; t = walk.nextNode()) {
    const re = /\\S+/g;
    for (let m = re.exec(t.nodeValue); m; m = re.exec(t.nodeValue)) {
      const r = document.createRange();
      r.setStart(t, m.index); r.setEnd(t, m.index + m[0].length);
      [...r.getClientRects()].filter(b => b.width > 0).forEach(b => out.push([m[0], b.left, b.right, b.top]));
    }
  }
  return out;
}"""
FIT_JS = """([tag, text, word]) => {
  const probe = document.createElement('span');
  const host = document.createElement(tag);
  host.textContent = word;
  host.style.cssText = 'width:max-content;margin:0;padding:0';
  document.body.appendChild(host);
  const one = host.getBoundingClientRect().width;
  host.remove();
  const box = document.createElement(tag);
  box.id = 'fit';
  box.textContent = text;
  box.style.cssText = 'width:' + Math.ceil(one + 12) + 'px;margin:0;padding:0;text-wrap:wrap';
  document.body.appendChild(box);
}"""


@pytest.mark.parametrize(
    "tag",
    [
        pytest.param("h2", id="a-heading"),
        pytest.param("label", id="a-label"),
        pytest.param("p", id="a-paragraph"),
        pytest.param("div", id="any-other-reading-text"),
    ],
)
def test_a_hyphenated_word_that_fits_the_next_line_is_never_split_at_its_hyphen(
    chromium, server: Server, tag: str
) -> None:
    with made_page(chromium, server, "") as page:
        page.evaluate(FIT_JS, [tag, "to before-upgrade", "before-upgrade"])
        frame(page)
        assert rows_of(page, "#fit", "before-upgrade") == 1


@pytest.mark.parametrize("tag", ["h2", "label"])
def test_a_hyphenated_file_names_extension_is_never_left_alone_on_the_next_line(
    chromium, server: Server, tag: str
) -> None:
    with made_page(chromium, server, "") as page:
        page.evaluate(FIT_JS, [tag, "See IDP-PROVIDER.md", "IDP-PROVIDER"])
        frame(page)
        assert rows_of(page, "#fit", "R.md") == 1


def test_a_pair_already_wider_than_its_line_is_left_unglued_for_good(chromium, server: Server) -> None:
    with made_page(chromium, server, "<div id='host'></div>") as page:
        page.evaluate(
            "() => { window.changes = 0; new MutationObserver(r => { window.changes += r.length; })"
            ".observe(document.getElementById('host'), {childList: true, subtree: true});"
            " document.getElementById('host').innerHTML ="
            " \"<p style='width:40px;overflow-wrap:anywhere'>counterspell-heavy</p>\"; }"
        )
        for _ in range(6):
            frame(page)
        before = page.evaluate("() => window.changes")
        for _ in range(6):
            frame(page)
        assert page.evaluate("() => window.changes") == before
        assert page.evaluate("() => document.querySelector('#host p').scrollWidth") <= 40


@pytest.mark.parametrize("display", ["flex", "grid"])
def test_a_kept_word_in_a_flex_or_grid_label_still_reads_as_one_run_of_text(
    chromium, server: Server, display: str
) -> None:
    body = (
        f"<label id='l' style='display:{display};width:260px;margin:0'>Build the deck around a "
        "two-card finisher and keep the rest of it honest</label>"
    )
    with made_page(chromium, server, body) as page:
        got = page.locator("#l").evaluate(LINES_JS)
        left = min(w[1] for w in got)
        for before, after in zip(got, got[1:], strict=False):
            same = abs(after[3] - before[3]) < 4
            assert (0 <= after[1] - before[2] < 12) if same else abs(after[1] - left) < 2, got


def test_a_technical_word_moves_to_the_next_line_whole_and_breaks_only_when_too_long(
    chromium, server: Server
) -> None:
    address = "http://claude.ai:37287/mcp"
    with made_page(chromium, server, "") as page:
        page.evaluate(
            "a => { const p = document.createElement('p'); p.id = 'c';"
            " p.innerHTML = 'Then open <code></code>';"
            " p.querySelector('code').textContent = a; p.style.cssText = 'margin:0;width:max-content';"
            " document.body.appendChild(p); }",
            address,
        )
        frame(page)
        wide = page.evaluate("() => document.querySelector('#c code').getBoundingClientRect().width")
        page.evaluate("w => { document.getElementById('c').style.width = w + 'px'; }", wide + 20)
        frame(page)
        assert rows_of(page, "#c", address) == 1
        page.evaluate("w => { document.getElementById('c').style.width = w + 'px'; }", wide * 0.7)
        frame(page)
        assert rows_of(page, "#c", address) > 1


def test_the_page_is_styled_with_transitions_off_before_they_are_let_run(chromium, server: Server) -> None:
    with made_page(chromium, server, "<p id='x'>here</p>", motion="no-preference") as page:
        script = page.evaluate("() => fetch('/static/topbar.js').then(r => r.text())")
        colour = page.evaluate(
            """js => {
              const root = document.documentElement, x = document.getElementById('x');
              root.classList.add('preload');
              getComputedStyle(x).color;
              const late = document.createElement('style');
              late.textContent = '#x{transition:color 60s linear;color:rgb(255, 0, 0)}';
              document.head.appendChild(late);
              (0, eval)(js);
              return [root.classList.contains('preload'), getComputedStyle(x).color];
            }""",
            script,
        )
        assert colour == [False, "rgb(255, 0, 0)"]


@pytest.mark.parametrize("arrives", [True, False], ids=["it-arrives", "it-fails"])
def test_transitions_stay_off_until_a_late_stylesheet_is_settled(
    chromium, server: Server, arrives: bool
) -> None:
    html = (
        "<!doctype html><html class='preload'><head><script>"
        "const l = document.createElement('link'); l.rel = 'stylesheet';"
        " l.href = '/static/site.css?late'; document.head.appendChild(l);</script></head><body>"
        "<script src='/static/topbar.js' onload='window.ran = true'></script></body></html>"
    )
    ctx = chromium.new_context()
    try:
        page = ctx.new_page()
        held: list = []
        page.route("**/static/site.css?late", lambda r: held.append(r))
        page.route(f"{server.base}/kept-late", lambda r: r.fulfill(content_type="text/html", body=html))
        page.goto(f"{server.base}/kept-late", wait_until="commit")
        page.wait_for_function("() => window.ran === true")
        poll(page, lambda: bool(held))
        assert page.evaluate("() => document.documentElement.classList.contains('preload')")
        if arrives:
            held[0].fulfill(status=200, content_type="text/css", body="body{margin:0}")
        else:
            held[0].abort()
        page.wait_for_function("() => !document.documentElement.classList.contains('preload')")
    finally:
        ctx.close()
