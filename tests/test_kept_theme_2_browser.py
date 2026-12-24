from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from .test_editor_browser import _link
from .test_scan_browser import _chromium_path
from .test_suggest_browser import Server
from .waits import open_page, redrawn, sized

pytest.importorskip("playwright")

PUT = """([html, big]) => {
  const root = document.documentElement;
  if (big) root.style.setProperty('font-size', '28px', 'important');
  else root.style.removeProperty('font-size');
  document.querySelector('main').innerHTML = html;
}"""

LINES = """(sel) => {
  const el = document.querySelector(sel), tops = [];
  const walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  for (let t = walk.nextNode(); t; t = walk.nextNode()) {
    const r = document.createRange();
    r.selectNodeContents(t);
    for (const q of r.getClientRects())
      if (q.width > 1 && !tops.some(y => Math.abs(y - q.top) < q.height / 2)) tops.push(q.top);
  }
  return tops.length;
}"""

LONE = """(sel) => {
  const el = document.querySelector(sel), node = el.firstChild;
  const last = () => {
    const words = [...node.nodeValue.matchAll(/\\S+/g)].map(m => {
      const r = document.createRange();
      r.setStart(node, m.index);
      r.setEnd(node, m.index + m[0].length);
      return r.getBoundingClientRect().top;
    });
    const end = words[words.length - 1];
    return {lines: new Set(words).size, last: words.filter(y => Math.abs(y - end) < 2).length};
  };
  let alone = 0, mended = 0;
  for (let w = 120; w <= 700; w += 3) {
    el.style.width = w + 'px';
    el.style.textWrap = 'wrap';
    const plain = last();
    el.style.textWrap = '';
    if (plain.lines < 2 || plain.last !== 1) continue;
    alone += 1;
    if (last().last > 1) mended += 1;
  }
  return {alone, mended};
}"""

BOX = """(sel) => {
  const r = document.querySelector(sel).getBoundingClientRect();
  return {left: r.left, right: r.right, top: r.top, bottom: r.bottom, width: r.width, height: r.height};
}"""

STYLE = """([sel, props]) => {
  const s = getComputedStyle(document.querySelector(sel));
  return Object.fromEntries(props.map(p => [p, s.getPropertyValue(p)]));
}"""


@pytest.fixture(scope="module")
def server(tmp_path_factory: pytest.TempPathFactory):
    s = Server(Path(tmp_path_factory.mktemp("vc05")), watchlists_enabled=True, writes_enabled=True)
    s.start()
    try:
        yield s
    finally:
        s.stop()


@pytest.fixture(scope="module")
def chromium():
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        yield browser
        browser.close()


def _open(
    chromium,
    server: Server,
    path: str = "/account",
    *,
    width: int = 1280,
    scripts: bool = True,
    sid: str | None = None,
    scheme: str = "light",
):
    ctx = chromium.new_context(
        viewport={"width": width, "height": 800}, java_script_enabled=scripts, color_scheme=scheme
    )
    sid = server.sign_in() if sid is None else sid
    if sid:
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
    page = ctx.new_page()
    open_page(page, server.base + path, idle=False)
    return ctx, page


@pytest.fixture(scope="module")
def desk(chromium, server: Server):
    ctx, page = _open(chromium, server, scripts=False)
    yield page
    ctx.close()


@pytest.fixture(scope="module")
def narrow(chromium, server: Server):
    ctx, page = _open(chromium, server, width=360, scripts=False)
    yield page
    ctx.close()


@pytest.fixture(scope="module")
def live(chromium, server: Server):
    ctx, page = _open(chromium, server)
    redrawn(page)
    yield page
    ctx.close()


def _put(page, html: str, *, big: bool = False) -> None:
    page.mouse.move(0, 0)
    page.evaluate(sized(PUT), [html, big])


def _box(page, sel: str) -> dict[str, float]:
    return page.evaluate(BOX, sel)


def _style(page, sel: str, *props: str) -> dict[str, str]:
    return page.evaluate(STYLE, [sel, list(props)])


def _menu(item: str) -> str:
    return (
        "<div style='text-align:right'><details class='dd' open style='display:inline-block'>"
        f"<summary>x</summary><div class='menu'>{item}</div></details></div>"
    )


def _lines(page, sel: str) -> int:
    return page.evaluate(LINES, sel)


def _rgb(value: str) -> list[float]:
    return [float(x) for x in re.findall(r"[\d.]+", value)][:3]


def _ratio(a: list[float], b: list[float]) -> float:
    def lum(rgb: list[float]) -> float:
        c = [v / 255 / 12.92 if v / 255 <= 0.04045 else ((v / 255 + 0.055) / 1.055) ** 2.4 for v in rgb]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]

    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_without_scripts_a_charts_labels_grow_with_the_text(desk) -> None:
    chart = "<div class='chart'><svg viewBox='0 0 300 100'><text x='9' y='50'>T1</text></svg></div>"
    sizes = []
    for big in (False, True):
        _put(desk, chart, big=big)
        sizes.append(float(_style(desk, ".chart text", "font-size")["font-size"].removesuffix("px")))
    assert sizes[1] >= sizes[0] * 1.9, sizes


def test_no_page_asks_another_host_for_a_font_or_any_other_asset(chromium, server: Server) -> None:
    ctx = chromium.new_context(bypass_csp=True)
    try:
        asked: list[str] = []
        own = urlsplit(server.base).netloc

        def gate(route) -> None:
            url = urlsplit(route.request.url)
            asked.append(route.request.url)
            route.continue_() if url.netloc == own else route.abort()

        ctx.route("**/*", gate)
        ctx.add_cookies([{"name": "mtg_session", "value": server.sign_in(), "url": server.base}])
        page = ctx.new_page()
        open_page(page, server.base + "/account")
        assert any(urlsplit(u).path == "/static/site.css" for u in asked), asked
        assert [u for u in asked if urlsplit(u).netloc != own] == []
    finally:
        ctx.close()


def test_on_the_dark_track_the_softer_word_reads_and_the_chosen_ring_stands_out(
    chromium, server: Server
) -> None:
    ctx, page = _open(chromium, server, "/lists/templates", sid=_link(server), scheme="dark")
    try:
        got = page.evaluate(
            """() => {
              const seg = document.querySelector('.lp-tabs');
              const other = seg.querySelector('a:not([aria-current])');
              other.insertAdjacentHTML('beforeend', "<span class='n'>3</span>");
              return {track: getComputedStyle(seg).backgroundColor,
                      ring: getComputedStyle(seg.querySelector('a[aria-current=page]')).boxShadow,
                      count: getComputedStyle(other.querySelector('.n:last-child')).color};
            }"""
        )
    finally:
        ctx.close()
    track = _rgb(got["track"])
    assert sum(track) < 250, got
    assert _ratio(_rgb(got["ring"]), track) >= 3, got
    assert _ratio(_rgb(got["count"]), track) >= 4.5, got


def test_at_large_text_an_icon_only_button_is_narrower_than_it_is_tall(desk) -> None:
    close = "<div class='notice once'><button class='close'>x</button></div>"
    _put(desk, close)
    assert _box(desk, ".close")["width"] >= 44
    _put(desk, close, big=True)
    got = _box(desk, ".close")
    assert 44 <= got["width"] <= got["height"] - 10, got


def test_a_buttons_height_grows_with_large_text_instead_of_staying_at_the_finger_size(desk) -> None:
    heights = []
    for big in (False, True):
        _put(desk, "<p><button>Go</button></p>", big=big)
        heights.append(_box(desk, "main button")["height"])
    assert heights[0] >= 44 and heights[1] >= heights[0] * 1.5, heights


def test_nothing_fades_in_while_the_page_is_not_yet_in(desk) -> None:
    _put(desk, "<p><button>Go</button></p><input type='text'>")
    assert desk.evaluate("() => document.documentElement.classList.contains('preload')")
    sels = ("body", "main button", "main input")
    held = [_style(desk, s, "transition-duration")["transition-duration"] for s in sels]
    desk.evaluate("() => document.documentElement.classList.remove('preload')")
    try:
        freed = [_style(desk, s, "transition-duration")["transition-duration"] for s in sels]
    finally:
        desk.evaluate("() => document.documentElement.classList.add('preload')")
    assert all(set(v.split(", ")) == {"0s"} for v in held), held
    assert all(set(v.split(", ")) != {"0s"} for v in freed), freed


@pytest.mark.parametrize(
    "html",
    [
        pytest.param("<p id='w'>{words}</p>", id="a-paragraph-leaves-no-word-alone"),
        pytest.param("<button id='w' style='display:block'>{words}</button>", id="a-buttons-two-lines"),
        pytest.param("<span id='w' class='ui-cap' style='display:block'>{words}</span>", id="a-capsule"),
    ],
)
def test_wrapping_words_do_not_leave_one_alone_on_the_last_line(desk, html: str) -> None:
    words = (
        "Save watchlists and card prices for each of the decks you keep and then share it all with the group"
    )
    _put(desk, html.format(words=words))
    got = desk.evaluate(LONE, "#w")
    assert got["alone"] >= 5 and got["mended"] >= got["alone"] * 0.7, got


def test_a_one_line_text_box_wraps_and_grows_until_its_whole_value_shows(desk) -> None:
    value = "Blue and white fliers that draw a card whenever they attack the other player"
    box = "<div style='width:240px'><textarea class='oneline' rows='1'>{}</textarea></div>"
    _put(desk, box.format("Fliers"))
    short = _box(desk, "textarea")["height"]
    _put(desk, box.format(value))
    got = desk.evaluate(
        """() => { const t = document.querySelector('textarea');
          return [t.scrollWidth - t.clientWidth, t.scrollHeight - t.clientHeight]; }"""
    )
    assert max(got) <= 1 and _box(desk, "textarea")["height"] > short * 1.3, got


def test_a_button_that_does_not_fit_beside_another_takes_the_whole_line_before_its_words_wrap(live) -> None:
    _put(
        live,
        "<div id='row' style='display:grid;grid-template-columns:1fr 1fr;gap:8px;width:360px'>"
        "<button class='btn' id='long'>Save the watchlists and the prices</button>"
        "<button class='btn'>Cancel</button></div>",
    )
    live.wait_for_selector("#long.btn-row")
    redrawn(live)
    assert _box(live, "#long")["width"] >= _box(live, "#row")["width"] - 1
    assert _lines(live, "#long") == 1


def test_a_button_used_as_a_link_in_a_sentence_looks_like_the_link_beside_it(desk) -> None:
    _put(desk, "<p>Read <a class='tlink' href='/x'>this</a> or <button class='tlink'>that</button>.</p>")
    props = ("text-decoration-line", "color", "background-color", "border-top-width", "padding-left")
    got = _style(desk, "button.tlink", *props)
    assert got == _style(desk, "a.tlink", *props) and got["text-decoration-line"] == "underline", got


def test_a_glued_pair_moves_to_the_next_line_whole(desk) -> None:
    _put(desk, "<div style='width:5.5em'>Deck of <span class='glue'>60 cards</span></div>")
    assert _lines(desk, ".glue") == 1


def test_an_export_lists_long_line_scrolls_sideways_and_is_never_broken(desk) -> None:
    line = "1x Asmoranomardicadaistinaculdacar (mh2) 186 [Maybeboard{noDeck}{noPrice}] ^Have,#37d67a^"
    _put(desk, f"<div class='ui-tafade' style='width:220px'><textarea>{line}</textarea></div>")
    got = desk.evaluate(
        """() => { const t = document.querySelector('textarea'), s = getComputedStyle(t);
          const room = t.clientHeight - parseFloat(s.paddingTop) - parseFloat(s.paddingBottom);
          t.style.height = '0'; t.style.minHeight = '0';
          const text = t.scrollHeight - parseFloat(s.paddingTop) - parseFloat(s.paddingBottom);
          return {over: t.scrollWidth - t.clientWidth, lines: text / parseFloat(s.lineHeight), room}; }"""
    )
    assert got["over"] > 100 and got["lines"] < 1.5, got
