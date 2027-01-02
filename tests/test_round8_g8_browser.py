from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from mtg_gateway import guide

from . import ui_matrix as M
from .test_look_points_browser import site as site
from .test_look_points_browser import visit as visit
from .waits import redrawn

TOOLS = "/guide/ref-tools"


@pytest.fixture
def screen(site) -> Iterator[Any]:
    server, sid, browser = site
    contexts = []

    def go(path: str, key: str, text: float = 1) -> Any:
        ctx = browser.new_context(**{d.key: d for d in M.DISPLAYS}[key].context())
        contexts.append(ctx)
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        page = ctx.new_page()
        M.open_page(page, server.base + path)
        if text > 1:
            page.evaluate(M.TEXT_SCALE, text)
        redrawn(page)
        return page

    yield go
    for ctx in contexts:
        ctx.close()


@pytest.mark.parametrize(("width", "text"), [(360, 1), (412, 2), (720, 1), (1440, 1), (1440, 2)])
def test_the_picture_of_a_topic_is_one_line_high_and_in_line(visit, width: int, text: float) -> None:
    page = visit("/guide/exp-approvals", width, text, touch=width < 900)
    got = page.evaluate(
        """() => { const h = document.querySelector('.gmain h1'), s = h.querySelector('svg');
        const g = document.createRange(); g.selectNodeContents(h.lastChild);
        const t = g.getClientRects()[0], b = s.getBoundingClientRect();
        return {size: parseFloat(getComputedStyle(h).fontSize), h: b.height, right: b.right, text: t.left,
          off: (b.top + b.bottom) / 2 - (t.top + t.bottom) / 2}; }"""
    )
    assert got["h"] <= got["size"] * 1.25, got
    assert abs(got["off"]) <= got["size"] * 0.12 and 0 < got["text"] - got["right"] < got["size"], got


@pytest.mark.parametrize("width", [360, 720, 1440])
def test_both_buttons_at_the_end_of_a_topic_centre_their_words(visit, width: int) -> None:
    page = visit("/guide/exp-approvals", width, touch=width < 900)
    got = page.evaluate(
        """() => [...document.querySelectorAll('.gturn .btn')].map(b => {
        const g = document.createRange(); g.selectNodeContents(b); const t = g.getBoundingClientRect(),
          r = b.getBoundingClientRect(); return (t.left - r.left) - (r.right - t.right); })"""
    )
    assert len(got) == 2 and all(abs(x) <= 3 for x in got), got


def test_the_pictures_of_the_side_list_stand_level_with_their_words(visit) -> None:
    page = visit("/guide/ref-keys", 1440, touch=False)
    got = page.evaluate(
        """() => [...document.querySelectorAll('.gside .gnav .part')].filter(p => p.offsetHeight).map(p => {
        const s = p.querySelector('svg').getBoundingClientRect();
        const g = document.createRange(); g.selectNodeContents([...p.querySelectorAll('*')].concat(p)
          .flatMap(e => [...e.childNodes]).find(n => n.nodeType === 3 && n.data.trim()));
        const t = g.getClientRects()[0]; return (s.top + s.bottom) / 2 - (t.top + t.bottom) / 2; })"""
    )
    assert got and all(abs(x) <= 1 for x in got), got


@pytest.mark.parametrize(("width", "text"), [(412, 2), (720, 1), (1440, 1)])
def test_key_caps_on_two_lines_never_touch(visit, width: int, text: float) -> None:
    page = visit("/guide/ref-keys", width, text, touch=width < 900)
    got = page.evaluate(
        """() => { const k = [...document.querySelectorAll('.guide td:nth-child(2) kbd')].map(
          e => e.getBoundingClientRect()); let least = 99;
        for (const a of k) for (const b of k) if (b.top > a.top + 4 && b.top < a.bottom + 40)
          least = Math.min(least, b.top - a.bottom); return least; }"""
    )
    assert got >= 3, got


@pytest.mark.parametrize("topic", ["ref-keys", "ref-syntax"])
def test_grey_boxes_have_one_inner_room(visit, topic: str) -> None:
    page = visit(f"/guide/{topic}", 1440, touch=False)
    for tag in ("code", "kbd"):
        rooms = page.locator(f".gmain {tag}").evaluate_all(
            "es => [...new Set(es.map(e => getComputedStyle(e).paddingInline))]"
        )
        assert len(rooms) <= 1, (topic, tag, rooms)


@pytest.mark.parametrize("text", [1, 2])
@pytest.mark.parametrize("width", [360, 412])
def test_tool_names_keep_their_box_on_one_line_and_start_with_the_text(
    visit, width: int, text: float
) -> None:
    page = visit(TOOLS, width, text)
    page.evaluate("() => document.querySelectorAll('details').forEach(d => { d.open = true; })")
    redrawn(page)
    got = page.evaluate(
        """() => { const c = [...document.querySelectorAll('.gadv td code')];
        const left = document.querySelector('.gmain p').getBoundingClientRect().left;
        const cells = [...document.querySelectorAll('.guide td')].filter(x => x.offsetWidth);
        return {plain: c.filter(e => getComputedStyle(e).backgroundColor === 'rgba(0, 0, 0, 0)').length,
          split: c.filter(e => e.offsetHeight > 2 * parseFloat(getComputedStyle(e).fontSize)).map(
            e => e.textContent),
          start: Math.max(...cells.map(e => { const s = getComputedStyle(e);
            return Math.abs(e.getBoundingClientRect().left + parseFloat(s.paddingLeft) - left); })),
          n: c.length, over: document.documentElement.scrollWidth - innerWidth}; }"""
    )
    assert got["n"] > 20 and got["plain"] == 0 and got["over"] <= 0, got
    longest = ["propose_custom_card_changes"] if (width, text) == (360, 2) else []
    assert got["split"] == longest and got["start"] <= 1, got


def test_the_search_of_the_side_list_stays_below_the_top_bar_at_the_end(visit) -> None:
    page = visit(TOOLS, 1440, touch=False)
    page.evaluate("window.scrollTo(0, 1e6)")
    redrawn(page)
    top = page.locator(".gside").evaluate("e => e.getBoundingClientRect().top")
    assert (
        abs(top - page.evaluate("4 * parseFloat(getComputedStyle(document.documentElement).fontSize)")) <= 1
    )


@pytest.mark.parametrize("client", ["claude", "chatgpt", "codex"])
def test_every_panel_of_the_setup_pages_ends_with_the_same_room(visit, client: str) -> None:
    page = visit(f"/install?for={client}", 1440, touch=False)
    got = page.evaluate(
        """() => [...document.querySelectorAll('.inst .card')].map(c => {
        const ol = c.lastElementChild; if (!ol || !ol.matches('.setup')) return null;
        const end = ol.lastElementChild.getBoundingClientRect().bottom;
        return Math.round(c.getBoundingClientRect().bottom - end -
          parseFloat(getComputedStyle(c).paddingBottom) - 1); }).filter(x => x !== null)"""
    )
    assert got and all(abs(x) <= 2 for x in got), got


def test_the_link_to_the_plain_text_looks_like_every_other_link(visit) -> None:
    page = visit("/install?for=claude", 1440, touch=False)
    look = (
        """e => { const s = getComputedStyle(e); return [s.color, s.textDecorationColor, s.fontWeight]; }"""
    )
    links = page.locator(".inst p a[href*='install.md']")
    assert links.count() >= 1
    color, line, weight = links.first.evaluate(look)
    assert color == line and weight == "400"


def test_a_short_name_stands_beside_steps_for(visit) -> None:
    got = visit("/install?for=chatgpt", 412, 2).evaluate(
        """() => { const k = document.querySelector('.stepsfor .sfk').getBoundingClientRect();
        return document.querySelector('.stepsfor .v').getBoundingClientRect().left >= k.right - 1; }"""
    )
    assert got


@pytest.mark.parametrize(("width", "text"), [(360, 1), (360, 2), (1440, 1)])
def test_copy_fields_have_one_typeface_and_one_inner_room(visit, width: int, text: float) -> None:
    page = visit("/install?for=chatgpt", width, text, touch=width < 900)
    got = page.locator(".inst .copyval").evaluate_all(
        "es => es.map(e => { const s = getComputedStyle(e); return [s.fontFamily, s.paddingInlineStart]; })"
    )
    assert len(got) > 2 and len({tuple(x) for x in got}) == 1, got


@pytest.mark.parametrize(("key", "text"), [("phone", 2), ("fold-800", 2), ("fold-open", 1)])
def test_the_way_back_to_the_top_ends_with_the_column(screen, key: str, text: float) -> None:
    page = screen(TOOLS, key, text)
    page.evaluate("window.scrollTo(0, 1e6)")
    redrawn(page)
    page.evaluate("window.scrollBy(0, -24)")
    redrawn(page)
    got = page.evaluate(
        """() => [document.querySelector('.gtop'), [...document.querySelectorAll('.gturn .btn')].pop()]
        .map(e => e.getBoundingClientRect().right)"""
    )
    assert abs(got[0] - got[1]) <= 1, got


@pytest.mark.parametrize(("key", "text"), [("fold-600", 1), ("laptop", 2)])
def test_a_table_of_two_columns_stands_side_by_side_where_it_fits(screen, key: str, text: float) -> None:
    got = screen("/guide/ref-assistant", key, text).evaluate(
        """() => { const c = [...document.querySelector('.guide tbody tr').cells];
        return [c.length, new Set(c.map(x => x.offsetTop)).size]; }"""
    )
    assert got == [2, 1]


LINES = """() => [...document.querySelectorAll('.setup li, .gmain li')].filter(
  l => l.querySelector('code:not(.copyval)') && !l.querySelector('.copyfield,kbd')).map(l => {
  const walk = document.createTreeWalker(l, NodeFilter.SHOW_TEXT), at = [], g = document.createRange();
  let n; while ((n = walk.nextNode())) { if (!n.data.trim() || !n.parentElement.offsetHeight
      || n.parentElement.closest('.btn,button,.sr-only,code')) continue;
    g.selectNodeContents(n); for (const r of g.getClientRects()) if (r.width > 4) at.push(r.top); }
  const y = at.sort((a, b) => a - b).filter((v, i, a) => !i || v - a[i - 1] > 3);
  const size = parseFloat(getComputedStyle(l).fontSize);
  const gaps = y.slice(1).map((v, i) => v - y[i]).filter(v => v < size * 2);
  return gaps.length ? Math.max(...gaps) - Math.min(...gaps) : 0; })"""


@pytest.mark.parametrize("text", [1, 2])
@pytest.mark.parametrize("path", ["/install?for=claude", "/install?for=chatgpt", "/guide/ref-syntax"])
def test_a_grey_box_makes_its_line_no_taller(screen, path: str, text: float) -> None:
    got = screen(path, "phone", text).evaluate(LINES)
    assert got and all(x <= text for x in got), got


@pytest.mark.parametrize("client", ["claude", "chatgpt"])
def test_an_address_in_a_grey_box_stands_on_the_line_of_its_sentence(screen, client: str) -> None:
    got = screen(f"/install?for={client}", "laptop", 2).evaluate(
        """() => [...document.querySelectorAll('.setup li .glue.shut:not(.words) code')].map(e => {
        const mark = (box, host) => { const s = document.createElement('span');
          s.style.cssText = 'display:inline-block;width:0;height:0'; host.insertBefore(s, box);
          const y = s.getBoundingClientRect().bottom; s.remove(); return y; };
        return Math.abs(mark(e.firstChild, e) - mark(e.parentElement, e.parentElement.parentElement)); })"""
    )
    assert got and max(got) <= 1, got


@pytest.mark.parametrize(("key", "text"), [("phone", 1), ("fold-800", 2)])
def test_the_chosen_name_of_steps_for_goes_whole_to_its_own_line(screen, key: str, text: float) -> None:
    got = screen("/install?for=skill", key, text).evaluate(
        """() => { const k = document.querySelector('.stepsfor .sfk').getBoundingClientRect();
        const e = document.querySelector('.stepsfor .v'), v = e.getBoundingClientRect();
        const g = document.createRange(); g.selectNodeContents(e);
        return [v.top >= k.bottom - 1, Math.abs(v.left - k.left),
          new Set([...g.getClientRects()].map(r => Math.round(r.top))).size]; }"""
    )
    assert got[0] and got[1] <= 1 and got[2] == 1, got


@pytest.mark.parametrize("key", ["phone", "fold-600", "fold-720", "fold-open", "laptop"])
def test_the_list_of_steps_for_is_as_wide_as_its_field(screen, key: str) -> None:
    page = screen("/install?for=skill", key)
    page.locator(".stepsfor > summary").click()
    got = page.evaluate(
        """() => ['.stepsfor .menu', '.stepsfor'].map(
        s => document.querySelector(s).getBoundingClientRect().width)"""
    )
    assert abs(got[0] - got[1]) <= 1, got


def test_the_next_step_comes_as_close_after_copy_as_after_a_button(screen) -> None:
    got = screen("/install?for=claude-code", "laptop", 2).evaluate(
        """() => [...document.querySelectorAll('.setup > li')].filter(l => l.nextElementSibling
          && l.querySelector('.copyfield')).map(l => l.nextElementSibling.getBoundingClientRect().top
          - Math.max(...[...l.querySelectorAll('.copyfield')].map(b => b.getBoundingClientRect().bottom)))"""
    )
    assert got and max(got) <= 22, got


def test_the_path_of_the_first_step_never_starts_a_line_with_its_arrow(screen) -> None:
    got = screen("/guide/tut-link", "phone", 2).evaluate(
        """() => { const a = document.querySelector(".gmain a[href='/account/details/archidekt']");
        const t = a.firstChild, i = t.data.indexOf('›'); const r = (n) => { const g = document.createRange();
          g.setStart(t, n); g.setEnd(t, n + 1); return g.getBoundingClientRect().top; };
        return [r(i), r(i - 2)]; }"""
    )
    assert abs(got[0] - got[1]) <= 1


@pytest.mark.parametrize("width", [320, 340, 360, 368, 384, 400])
def test_a_topic_title_at_double_text_keeps_every_word_whole_by_its_icon(visit, width: int) -> None:
    for topic in ("exp-approvals", "how-signout", "ref-tools", "ref-keys", "exp-privacy"):
        page = visit(f"/guide/{topic}", width, 2, touch=True)
        got = page.evaluate(
            """() => {
              const h = document.querySelector('.gmain .ui-head h1');
              const n = [...h.childNodes].find(x => x.nodeType === 3), r = document.createRange();
              const split = [];
              let first = null;
              for (const m of n.data.matchAll(/\\S+/g)) {
                r.setStart(n, m.index); r.setEnd(n, m.index + m[0].length);
                const tops = [...r.getClientRects()].map(x => Math.round(x.top));
                if (first === null) first = tops[0];
                if (new Set(tops).size > 1) split.push(m[0]);
              }
              const icon = h.querySelector('svg').getBoundingClientRect();
              return {split, beside: Math.abs(first - icon.top) < icon.height / 2};
            }"""
        )
        assert got["split"] == [] and (got["beside"] or width != 360), (topic, got)


@pytest.mark.parametrize("fault", ["no connection", "server", "no json", "null", "busy", "signed out"])
@pytest.mark.parametrize("path", ["/guide/ref-tools", "/guide/search?q=deck"])
def test_a_guide_search_that_fails_says_so_and_leaves_no_old_hits(visit, path: str, fault: str) -> None:
    page = visit(path, 1440, touch=False)
    page.locator("#guide-q").fill("proposal")
    page.wait_for_function("() => !document.getElementById('guide-results').hidden")

    def answer(route: Any) -> None:
        if fault == "no connection":
            route.abort()
        elif fault == "null":
            route.fulfill(status=500, content_type="application/json", body="null")
        elif fault == "busy":
            body = '{"ok": false, "error": "busy", "message": "Nothing was changed; try again."}'
            head = {"X-MTG-Busy": "1"}
            route.fulfill(status=503, content_type="application/json", headers=head, body=body)
        elif fault == "no json":
            route.fulfill(status=502, content_type="text/html", body="<h1>Bad gateway</h1>")
        else:
            code = 500 if fault == "server" else 401
            route.fulfill(status=code, content_type="application/json", body='{"ok": false}')

    page.route("**/guide/search.json*", answer)
    page.locator("#guide-q").fill("proposals")
    page.wait_for_function("() => !/match/.test(document.getElementById('guide-status').textContent)")
    page.wait_for_function("() => document.getElementById('guide-status').textContent !== ''")
    said = page.locator("#guide-status").inner_text()
    assert "the guide could not be searched" in said.lower() and "change" not in said, said
    assert ("Try again." in said) == (fault != "signed out"), said
    assert page.locator("#guide-results").is_hidden() and not page.locator("#guide-results a").count()
    assert page.locator(".gstatic:visible").count() == 0
    assert said.count("ry again") <= 1, said
    page.unroute("**/guide/search.json*")
    page.locator("#guide-q").fill("proposal")
    page.wait_for_function("() => /match/.test(document.getElementById('guide-status').textContent)")


def test_the_gap_under_a_topic_title_and_over_a_list_is_the_same_everywhere(visit) -> None:
    gaps = {}
    for topic in ("how-restore", "how-scan", "how-organise"):
        page = visit(f"/guide/{topic}", 1440, touch=False)
        gaps[topic] = page.evaluate(
            """() => {
              const head = document.querySelector('.gmain .ui-head');
              return Math.round(head.nextElementSibling.getBoundingClientRect().top
                - head.getBoundingClientRect().bottom);
            }"""
        )
    assert len(set(gaps.values())) == 1 and min(gaps.values()) >= 6, gaps
    over = {}
    for topic, kind in (("how-collection", "ul"), ("how-approve", "ol")):
        page = visit(f"/guide/{topic}", 1440, touch=False)
        over[topic] = page.evaluate(
            """(kind) => {
              const list = document.querySelector('.gmain ' + kind), before = list.previousElementSibling;
              return Math.round(list.getBoundingClientRect().top - before.getBoundingClientRect().bottom);
            }""",
            kind,
        )
    assert len(set(over.values())) == 1, over


@pytest.mark.parametrize("path", ["/guide", "/guide/ref-tools", "/guide/search"])
def test_a_reader_who_is_not_signed_in_can_search_the_guide(site, path: str) -> None:
    server, _sid, browser = site
    ctx = browser.new_context()
    try:
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        M.open_page(page, server.base + path)
        page.locator("#guide-q").fill("proposal")
        page.wait_for_function("() => /match/.test(document.getElementById('guide-status').textContent)")
        assert page.locator("#guide-results a").count() and not errors
        page.route("**/guide/search.json*", lambda route: route.abort())
        page.locator("#guide-q").fill("proposals")
        page.wait_for_function(
            "() => /could not be searched/.test(document.getElementById('guide-status').textContent)"
        )
        assert not page.locator("#guide-results a").count() and not errors
    finally:
        ctx.close()


def test_the_guide_lists_the_more_menu_of_a_deck_as_it_opens(visit) -> None:
    page = visit("/decks/42", 1440, touch=False)
    page.locator("button.deckmenu").first.click()
    page.wait_for_selector(".ctxmenu[role=menu]")
    shown = page.evaluate(
        "() => [...document.querySelectorAll('.ctxmenu [role=menuitem]')].map(e => e.innerText.trim())"
    )
    assert [x for x in guide.DECK_MENU if x in shown] == shown, shown
    assert set(guide.DECK_MENU) - set(shown) <= {guide.WATCH_ENTRY}, shown
