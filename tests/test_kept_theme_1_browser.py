from __future__ import annotations

import re
from contextlib import contextmanager
from pathlib import Path

import pytest

from .test_editor_browser import _link
from .test_scan_browser import _chromium_path
from .test_suggest_browser import Server
from .test_text_zoom_browser import ROOT_200
from .waits import open_page, redrawn

pytest.importorskip("playwright")

APP_UA = "Mozilla/5.0 (Linux; Android 16) Chrome/140 Mobile Safari/537.36 MTGAssistant/0.6.4"
PHONE = {"viewport": {"width": 390, "height": 800}, "has_touch": True, "is_mobile": True}
TABLET = {"viewport": {"width": 800, "height": 1000}, "has_touch": True, "is_mobile": True}
DESK = {"viewport": {"width": 1280, "height": 900}}


@pytest.fixture
def server(tmp_path: Path):
    s = Server(tmp_path, watchlists_enabled=True, writes_enabled=True)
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


@contextmanager
def _page(
    chromium, server: Server, path: str = "/account", *, scripts: bool = True, sid: str = "", **context
):
    ctx = chromium.new_context(color_scheme="light", **(context or DESK))
    try:
        ctx.add_cookies([{"name": "mtg_session", "value": sid or server.sign_in(), "url": server.base}])
        page = ctx.new_page()
        if scripts:
            open_page(page, server.base + path, idle=False)
            redrawn(page)
        else:
            open_page(page, server.base + path, idle=False)
        yield page
    finally:
        ctx.close()


def _text_200(page) -> None:
    page.evaluate(ROOT_200)
    redrawn(page)


def _rgba(value: str) -> list[float]:
    got = [float(x) for x in re.findall(r"[\d.]+", value)]
    return got + [1.0] * (4 - len(got))


def _lum(rgb: list[float]) -> float:
    out = [c / 255 / 12.92 if c / 255 <= 0.04045 else ((c / 255 + 0.055) / 1.055) ** 2.4 for c in rgb[:3]]
    return 0.2126 * out[0] + 0.7152 * out[1] + 0.0722 * out[2]


def _ratio(a: list[float], b: list[float]) -> float:
    hi, lo = sorted((_lum(a), _lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_the_search_box_on_a_page_may_fetch_its_suggestions(chromium, server: Server) -> None:
    with _page(chromium, server, "/decks") as page:
        page.fill(".topbar .topsearch input", "Shelo")
        page.wait_for_selector(".topbar .topsearch .suggest-list li[data-name]", timeout=5000)


def test_the_chosen_segment_and_the_softer_tab_count_stand_out_on_their_track(
    chromium, server: Server
) -> None:
    with _page(chromium, server, "/lists/templates", sid=_link(server)) as page:
        got = page.evaluate(
            """() => {
              const seg = document.querySelector('.lp-tabs');
              const on = seg.querySelector('a[aria-current=page]');
              const other = seg.querySelector('a:not([aria-current])');
              other.insertAdjacentHTML('beforeend', "<span class='n'>3</span>");
              const n = other.querySelector('.n:last-child');
              return {track: getComputedStyle(seg).backgroundColor, ring: getComputedStyle(on).boxShadow,
                      count: getComputedStyle(n).color};
            }"""
        )
    track = _rgba(got["track"])
    ring = _rgba(got["ring"][: got["ring"].index(")") + 1])
    assert _ratio(ring, track) >= 3, got
    assert _ratio(_rgba(got["count"]), track) >= 4.5, got


def test_a_link_in_running_text_is_the_text_colour_and_underlined_not_blue(chromium, server: Server) -> None:
    with _page(chromium, server) as page:
        got = page.evaluate(
            """() => {
              const p = document.createElement('p');
              p.innerHTML = 'Read <a href="/elsewhere">the guide</a> first.';
              document.querySelector('main').append(p);
              const a = getComputedStyle(p.querySelector('a'));
              return {link: a.color, text: getComputedStyle(p).color, line: a.textDecorationLine};
            }"""
        )
    assert got["link"] == got["text"] and "underline" in got["line"], got


def test_the_light_banners_pale_text_reads_even_over_white_art(chromium, server: Server) -> None:
    with _page(chromium, server, "/decks/42") as page:
        got = page.evaluate(
            """() => ({shade: getComputedStyle(document.querySelector('.banner .shade')).backgroundImage,
                       text: getComputedStyle(document.querySelector('.banner .row')).color})"""
        )
    stops = [_rgba(m) for m in re.findall(r"rgba\([^)]*\)", got["shade"])]
    assert stops, got
    for r, g, b, a in stops:
        under = [c * a + 255 * (1 - a) for c in (r, g, b)]
        assert _ratio(_rgba(got["text"]), under) >= 4.5, (got, under)


def test_the_number_of_a_tenth_list_item_stays_inside_the_lists_room(chromium, server: Server) -> None:
    with _page(chromium, server) as page:
        got = page.evaluate(
            """() => {
              const ol = document.createElement('ol');
              ol.innerHTML = '<li>step</li>'.repeat(12);
              document.querySelector('main').append(ol);
              const li = getComputedStyle(ol.lastElementChild);
              const c = document.createElement('canvas').getContext('2d');
              c.font = li.fontSize + ' ' + li.fontFamily;
              const room = parseFloat(getComputedStyle(ol).paddingLeft);
              return {room, number: c.measureText('12. ').width};
            }"""
        )
    assert got["room"] >= got["number"], got


def test_a_wrapped_label_beside_an_icon_keeps_its_lines_against_the_icon(chromium, server: Server) -> None:
    with _page(chromium, server) as page:
        lefts = page.evaluate(
            """() => {
              const b = document.createElement('button');
              b.style.width = '12rem';
              b.innerHTML = '<svg width="20" height="20"></svg><span>Download every card as a file</span>';
              document.querySelector('main').append(b);
              const r = document.createRange();
              r.selectNodeContents(b.querySelector('span'));
              return [...r.getClientRects()].map(x => Math.round(x.left));
            }"""
        )
    assert len(lefts) > 1 and max(lefts) - min(lefts) <= 1, lefts


TABS = """() => [...document.querySelectorAll('.tabbar > a, .tabbar > details.more')]
  .filter(e => e.getClientRects().length)
  .map(e => ({w: e.getBoundingClientRect().width,
    icon: e.querySelector('svg').getBoundingClientRect().width}))"""


def test_phone_tabs_are_all_one_width_and_their_icons_grow_with_the_text(chromium, server: Server) -> None:
    with _page(chromium, server, "/account", **PHONE) as page:
        at_100 = page.evaluate(TABS)
        _text_200(page)
        at_200 = page.evaluate(TABS)
    for tabs in (at_100, at_200):
        widths = [t["w"] for t in tabs]
        assert len(tabs) >= 4 and max(widths) - min(widths) <= 1, widths
    assert at_200[0]["icon"] >= at_100[0]["icon"] * 1.5, (at_100, at_200)


def test_a_phone_tabs_label_is_held_to_one_line_for_the_script_to_zoom(chromium, server: Server) -> None:
    with _page(chromium, server, "/account", **PHONE) as page:
        lines = page.evaluate(
            """() => [...document.querySelectorAll('.tabbar .lbl')].filter(l => l.getClientRects().length)
              .map(l => {
                l.textContent = 'My own assistant';
                l.parentElement.style.width = '3rem';
                const r = document.createRange();
                r.selectNodeContents(l);
                return r.getClientRects().length;
              })"""
        )
    assert lines and set(lines) == {1}, lines


def test_the_rails_active_pill_holds_its_icon_at_large_text_with_the_label_below(
    chromium, server: Server
) -> None:
    with _page(chromium, server, "/decks", **TABLET) as page:
        _text_200(page)
        got = page.evaluate(
            """() => {
              const a = document.querySelector('.tabbar > a[aria-current=page]');
              const pill = getComputedStyle(a, '::before');
              const top = a.getBoundingClientRect().top;
              const icon = a.querySelector('svg').getBoundingClientRect();
              return {pill: [parseFloat(pill.top), parseFloat(pill.top) + parseFloat(pill.height)],
                      icon: [icon.top - top, icon.bottom - top],
                      label: a.querySelector('.lbl').getBoundingClientRect().top - top};
            }"""
        )
    assert got["pill"][0] <= got["icon"][0] and got["icon"][1] <= got["pill"][1], got
    assert got["label"] >= got["pill"][1] - 1, got


def test_the_rail_lists_mores_pages_itself_so_the_more_tab_is_hidden(chromium, server: Server) -> None:
    shown = """() => ({more: document.querySelector('.tabbar details.more').getClientRects().length,
      extra: [...document.querySelectorAll('.tabbar > .railonly')].filter(e => e.getClientRects().length)
        .length})"""
    with _page(chromium, server, "/decks", **PHONE) as page:
        phone = page.evaluate(shown)
    with _page(chromium, server, "/decks", **TABLET) as page:
        rail = page.evaluate(shown)
    assert phone["more"] > 0 and phone["extra"] == 0, phone
    assert rail["more"] == 0 and rail["extra"] > 0, rail


@pytest.mark.parametrize("mark", ["more-start", "more-end"])
def test_the_rails_tabs_never_move_when_a_fade_comes_and_goes(chromium, server: Server, mark: str) -> None:
    short = {**TABLET, "viewport": {"width": 800, "height": 420}}
    with _page(chromium, server, "/decks", **short) as page:
        _text_200(page)
        got = page.evaluate(
            """mark => {
              const bar = document.querySelector('.tabbar');
              const at = () => { bar.scrollTop = 0; return [bar.scrollHeight,
                ...[...bar.querySelectorAll(':scope > a')].map(a => a.offsetTop)]; };
              bar.classList.remove('more-start', 'more-end');
              const without = at();
              bar.classList.add(mark);
              return {without, with: at(), drawn: getComputedStyle(bar, mark === 'more-start' ? '::before'
                : '::after').height};
            }""",
            mark,
        )
    assert got["drawn"] != "auto" and got["with"] == got["without"], got


RAIL = """() => ({rail: getComputedStyle(document.querySelector('.tabbar')).flexDirection,
  shown: getComputedStyle(document.querySelector('.tabbar')).display,
  links: getComputedStyle(document.querySelector('.topbar nav.site')).display,
  navrail: document.body.classList.contains('navrail')})"""


def test_the_android_app_keeps_the_touch_layout_on_a_very_wide_screen(chromium, server: Server) -> None:
    wide = {"viewport": {"width": 1400, "height": 900}, "user_agent": APP_UA}
    with _page(chromium, server, "/decks", **wide) as page:
        got = page.evaluate(RAIL)
    assert (got["shown"], got["rail"], got["links"]) == ("flex", "column", "none"), got


def test_a_computers_top_bar_whose_links_would_wrap_becomes_the_rail(chromium, server: Server) -> None:
    with _page(chromium, server, "/decks", viewport={"width": 1000, "height": 800}) as page:
        _text_200(page)
        page.wait_for_function("() => document.body.classList.contains('navrail')", timeout=5000)
        got = page.evaluate(RAIL)
    assert (got["shown"], got["rail"], got["links"]) == ("flex", "column", "none"), got


def test_without_scripts_wrapped_links_stay_between_the_brand_and_the_account_in_tab_order(
    chromium, server: Server
) -> None:
    plain = {"viewport": {"width": 800, "height": 800}, "java_script_enabled": False}
    with _page(chromium, server, "/decks", scripts=False, **plain) as page:
        page.evaluate(ROOT_200)
        got = page.evaluate(
            """() => {
              const box = s => document.querySelector(s).getBoundingClientRect();
              const links = [...document.querySelectorAll('.topbar nav.site a, .topbar nav.site summary')]
                .filter(e => e.getClientRects().length).map(e => e.getBoundingClientRect());
              const last = links[links.length - 1];
              return {brand: box('.topbar .brand').right, first: links[0].left,
                      lastTop: last.top, lastBottom: last.bottom,
                      rows: new Set(links.map(l => Math.round(l.top))).size,
                      account: box('.topbar .right').bottom, accountLeft: box('.topbar .right').left,
                      lastRight: Math.max(...links.map(l => l.right))};
            }"""
        )
    assert got["rows"] > 1, got
    assert got["brand"] <= got["first"], got
    assert got["lastTop"] < got["account"] and got["account"] >= got["lastBottom"] - 2, got
    assert got["lastRight"] <= got["accountLeft"] + 1, got


def test_only_the_top_bar_of_the_900_px_layout_keys_off_a_touch_screen(chromium, server: Server) -> None:
    with _page(chromium, server) as page:
        got = page.evaluate(
            """() => {
              const out = [];
              const styles = r => r.selectorText ? [r.selectorText] : [...(r.cssRules || [])].flatMap(styles);
              const walk = rules => [...rules].forEach(r => {
                if (r.media) out.push([r.media.mediaText, styles(r)]);
                if (r.cssRules) walk(r.cssRules);
              });
              [...document.styleSheets].forEach(s => walk(s.cssRules));
              return out.filter(([m]) => /(min-width: 900px|width >= 900px)/.test(m));
            }"""
        )
    touch = [(m, sel) for m, sel in got if "pointer" in m or "hover" in m]
    assert [m for m, _ in got if "pointer" not in m and "hover" not in m], got
    assert [(m, s) for m, sel in touch for s in sel if "topbar" not in s and "tabbar" not in s] == []


def test_a_short_window_scrolls_the_card_menu_instead_of_squeezing_its_list(chromium, server: Server) -> None:
    with _page(chromium, server, viewport={"width": 1000, "height": 300}) as page:
        got = page.evaluate(
            """() => {
              const m = document.createElement('div');
              m.className = 'ctxmenu cs-menu';
              m.innerHTML = '<button>Open</button>'.repeat(8)
                + '<div style="overflow:auto">' + '<button>Move to</button>'.repeat(8) + '</div>';
              document.body.append(m);
              const list = m.querySelector('div');
              return {list: list.clientHeight, whole: list.scrollHeight,
                      menu: m.clientHeight, all: m.scrollHeight};
            }"""
        )
    assert got["all"] > got["menu"], got
    assert got["list"] == got["whole"], got


def test_the_search_boxs_own_width_is_20rem_whatever_font_the_input_has(chromium, server: Server) -> None:
    with _page(chromium, server, "/decks") as page:
        got = page.evaluate(
            """() => {
              const box = document.querySelector('.topbar .topsearch .box');
              const input = box.querySelector('input');
              const own = () => { box.style.width = 'max-content';
                const w = box.getBoundingClientRect().width; box.style.width = ''; return w; };
              const usual = own();
              input.style.fontSize = '8px';
              return {usual, small: own(),
                      rem: parseFloat(getComputedStyle(document.documentElement).fontSize)};
            }"""
        )
    assert abs(got["usual"] - 20 * got["rem"]) <= 1 and abs(got["small"] - got["usual"]) <= 1, got


def test_the_search_hint_never_touches_the_magnifier_at_large_text(chromium, server: Server) -> None:
    with _page(chromium, server, "/decks") as page:
        _text_200(page)
        got = page.evaluate(
            """() => {
              const box = document.querySelector('.topbar .topsearch .box');
              const input = box.querySelector('input');
              const css = getComputedStyle(input);
              const text = input.getBoundingClientRect().left + parseFloat(css.paddingLeft)
                + parseFloat(css.borderLeftWidth);
              return {text, icon: box.querySelector(':scope > svg').getBoundingClientRect().right};
            }"""
        )
    assert got["text"] >= got["icon"] + 2, got
