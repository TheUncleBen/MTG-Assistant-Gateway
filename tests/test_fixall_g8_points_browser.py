from __future__ import annotations

import pytest

from .test_fixall_g8_browser import BOX, _box
from .test_look_points_browser import redrawn
from .test_look_points_browser import site as site
from .test_look_points_browser import visit as visit
from .test_text_zoom_browser import ROOT_200
from .waits import resize


def test_the_table_of_modes_is_stacked_before_its_columns_get_too_narrow(visit) -> None:
    for width, stacked in ((673, True), (1280, False)):
        page = visit("/guide/ref-approval", width, touch=width < 1000)
        cells = page.locator(".guide tbody tr:first-child td").evaluate_all("cs => cs.map(c => c.offsetTop)")
        assert (len(set(cells)) == 4) is stacked, width


@pytest.mark.parametrize("text", [1, 2])
def test_no_line_stands_under_the_last_row_of_a_guide_table(visit, text: int) -> None:
    page = visit("/guide/ref-tools", 673, text)
    lines = page.locator(".gadv tbody tr").evaluate_all(
        """rs => [rs.at(-2), rs.at(-1)].map(r => [r, ...r.children].some(
        e => parseFloat(getComputedStyle(e).borderBottomWidth) > 0))"""
    )
    assert lines == [True, False]


def test_a_lone_next_button_has_its_words_in_the_middle(visit) -> None:
    page = visit("/guide/tut-start", 720)
    b = _box(page, ".gturn .btn")
    left = page.locator(".gturn .btn").evaluate(
        "b => { const r = document.createRange(); r.selectNodeContents(b);"
        " return r.getBoundingClientRect().x; }"
    )
    right = page.locator(".gturn .btn svg").evaluate(BOX)["r"]
    assert abs((left - b["x"]) - (b["r"] - right)) <= 3
    assert page.locator(".gturn .btn").count() == 1


@pytest.mark.parametrize(("width", "text", "beside"), [(1280, 2, False), (1280, 1, True), (900, 1, True)])
def test_the_list_of_topics_folds_away_where_the_letters_are_large(
    visit, width: int, text: int, beside: bool
) -> None:
    page = visit("/guide/how-approve", width, text, touch=False)
    side, main = _box(page, ".gside"), _box(page, ".gmain")
    assert (side["r"] <= main["x"]) is beside
    assert page.locator(".gnav summary").is_visible() is not beside
    assert page.locator(".gnav nav").is_visible() is beside
    if not beside:
        page.locator(".gnav summary").click()
        assert page.locator(".gnav nav a[aria-current=page]").is_visible()


def test_the_way_back_to_the_top_shows_over_long_search_results(visit) -> None:
    page = visit("/guide/search?q=deck", 412, 2)
    top = page.locator(".gtop")
    assert not top.is_visible()
    page.evaluate("window.scrollTo(0, 3000)")
    redrawn(page)
    assert not top.is_visible()
    page.evaluate("window.scrollBy(0, -200)")
    top.wait_for(state="visible")
    top.click()
    page.wait_for_function("window.scrollY < 5")


def test_every_place_of_the_word_is_marked_while_typing(visit) -> None:
    page = visit("/guide", 1280, touch=False)
    page.locator("#guide-q").fill("deck")
    page.locator("#guide-results li").first.wait_for()
    for snip in page.locator("#guide-results .snip").all():
        said = snip.inner_text().lower()
        assert snip.locator("mark").count() == said.count("deck")


def test_copy_stands_beside_every_command_that_fits_on_one_line(visit) -> None:
    page = visit("/install?for=codex", 720)
    lines = page.locator(".copyline").evaluate_all(
        """ls => ls.map(l => l.children[1].getBoundingClientRect().top
        < l.children[0].getBoundingClientRect().bottom)"""
    )
    assert len(lines) >= 2 and all(lines)
    page = visit("/install?for=codex", 360, 2)
    assert _box(page, ".copyline .btn")["y"] >= _box(page, ".copyline .copyval")["b"]


def test_a_code_word_has_the_same_little_room_before_a_mark_as_elsewhere(visit) -> None:
    page = visit("/install?for=claude", 1366, 2, touch=False)
    assert page.locator(".inst .glue.led code").count() and page.locator(".inst .glue.shut code").count()
    room = page.locator(".inst code:not(.copyline *, .mdaddr *)").evaluate_all(
        """cs => cs.map(c => { const s = getComputedStyle(c), f = parseFloat(s.fontSize);
        return [parseFloat(s.paddingLeft) / f, parseFloat(s.paddingRight) / f]; })"""
    )
    sides = [side for pair in room for side in pair]
    assert sides and min(sides) > 0.05 and max(sides) < 0.45 and max(sides) - min(sides) < 0.01, room


@pytest.mark.parametrize("path", ["/install?for=claude", "/install?for=chatgpt", "/install?for=claude-code"])
@pytest.mark.parametrize(
    ("width", "text"),
    [
        (320, 1.3),
        (344, 1.65),
        (360, 1.4),
        (360, 1.5),
        (360, 1.75),
        (375, 1.75),
        (384, 1.5),
        (412, 2),
        (430, 2),
    ],
)
def test_a_setup_page_comes_to_rest_with_no_bracket_or_comma_alone(
    visit, path: str, width: int, text: float
) -> None:
    page = visit(path, width, text)
    changes = page.evaluate(
        """() => new Promise(done => { let n = 0; const m = new MutationObserver(l => { n += l.length; });
        m.observe(document.querySelector('main'), {subtree: true, attributes: true, childList: true,
          characterData: true}); setTimeout(() => done(n), 600); })"""
    )
    assert changes == 0
    alone = page.locator(".inst .glue:is(.led,.shut)").evaluate_all(
        """gs => gs.filter(g => { const w = document.createTreeWalker(g, NodeFilter.SHOW_TEXT), all = [];
          while (w.nextNode()) for (let i = 0; i < w.currentNode.data.length; i++) {
            const r = document.createRange(); r.setStart(w.currentNode, i); r.setEnd(w.currentNode, i + 1);
            const q = r.getBoundingClientRect(); if (q.width) all.push(q); }
          const apart = (a, b) => Math.abs(a.bottom - b.bottom) > b.height / 2;
          return g.matches('.led') && apart(all[0], all[1])
            || g.matches('.shut') && apart(all.at(-1), all.at(-2)); }).map(g => g.textContent)"""
    )
    assert alone == []


@pytest.mark.parametrize("topic", ["ref-tools", "ref-approval", "ref-pages", "how-app"])
def test_the_search_field_stays_above_the_list_of_topics(visit, topic: str) -> None:
    page = visit(f"/guide/{topic}", 1280, touch=False)
    field, bar = _box(page, "#guide-q"), _box(page, "header")
    assert field["y"] >= bar["b"] - 1
    chosen = _box(page, ".gside [aria-current=page]")
    assert chosen["y"] >= field["b"] and chosen["b"] <= page.viewport_size["height"]
    page.locator("#guide-q").fill("deck")
    page.locator("#guide-results li").first.wait_for()
    side = _box(page, ".gside")
    assert side["b"] <= page.viewport_size["height"] + 1
    assert _box(page, ".gside .gnav")["y"] >= _box(page, "#guide-results")["b"] - 1


@pytest.mark.parametrize("width", [720, 1280])
def test_no_cell_of_the_table_of_modes_runs_over_many_lines(visit, width: int) -> None:
    page = visit("/guide/ref-approval", width, touch=width < 1000)
    lines = page.locator(".guide tbody td").evaluate_all(
        "cs => cs.map(c => c.getBoundingClientRect().height / parseFloat(getComputedStyle(c).lineHeight))"
    )
    assert len(lines) == 12 and max(lines) < 6, lines
    assert "Exceptions in Full auto: you press Apply for " in page.locator(".guide").inner_text()


@pytest.mark.parametrize("height", [600, 900])
@pytest.mark.parametrize("topic", ["how-app", "ref-approval"])
def test_the_search_field_stays_in_view_at_the_end_of_a_topic(visit, topic: str, height: int) -> None:
    page = visit(f"/guide/{topic}", 1280, touch=False)
    resize(page, {"width": 1280, "height": height})
    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    redrawn(page)
    assert _box(page, ".gsearch label")["y"] >= _box(page, "header")["b"] - 1


def test_a_long_list_of_results_fades_and_leaves_room_for_the_topics(visit) -> None:
    page = visit("/guide/how-app", 1280, touch=False)
    for height, whole in ((1200, 4), (900, 3), (720, 1), (600, 1), (460, 0)):
        resize(page, {"width": 1280, "height": height})
        page.locator("#guide-q").fill("deck")
        page.locator("#guide-results li").first.wait_for()
        redrawn(page)
        shown = page.locator("#guide-results")
        assert shown.evaluate("e => e.scrollHeight > e.clientHeight + 1")
        assert "more-end" in shown.get_attribute("class")
        assert "gradient" in shown.evaluate("e => getComputedStyle(e).maskImage")
        assert _box(page, ".gside .gnav")["h"] >= 50
        room, topics = _box(page, "#guide-results"), _box(page, ".gside .gnav")
        assert room["b"] <= topics["y"] + 1, height
        hits = page.locator("#guide-results li").evaluate_all(
            "ls => ls.map(l => l.getBoundingClientRect().bottom)"
        )
        assert sum(b <= room["b"] + 1 for b in hits) >= whole, height
        shown.evaluate("e => { e.scrollTop = e.scrollHeight; }")
        redrawn(page)
        assert "more-end" not in shown.get_attribute("class")
        page.locator("#guide-q").fill("")
        shown.wait_for(state="hidden")


@pytest.mark.parametrize(("width", "height", "text"), [(920, 720, 1), (1280, 460, 1.3), (1280, 900, 1)])
def test_a_result_reached_by_key_shows_its_title(visit, width: int, height: int, text: float) -> None:
    page = visit("/guide/how-app", width, text, touch=False)
    resize(page, {"width": width, "height": height})
    page.locator("#guide-q").fill("deck")
    page.locator("#guide-results li").first.wait_for()
    hits = page.locator("#guide-results a").count()
    above = """() => { const a = document.activeElement, t = a.querySelector('.t') || a;
      const list = document.querySelector('#guide-results');
      return t.getBoundingClientRect().top - list.getBoundingClientRect().top; }"""
    page.keyboard.press("ArrowDown")
    seen = [page.evaluate(above)]
    for key in ["ArrowDown"] * (hits - 1) + ["ArrowUp"] * (hits - 1):
        page.keyboard.press(key)
        seen.append(page.evaluate(above))
    assert min(seen) >= 0 and max(seen) < _box(page, "#guide-results")["h"], seen


def test_one_long_result_is_whole_where_there_is_room(visit) -> None:
    page = visit("/guide/how-app", 1280, touch=False)
    resize(page, {"width": 1280, "height": 600})
    page.locator("#guide-q").fill("Moxfield")
    page.locator("#guide-results li").first.wait_for()
    assert page.locator("#guide-results").evaluate("e => e.scrollHeight <= e.clientHeight + 1")
    assert _box(page, ".gside .gnav")["h"] >= 50


def test_a_press_on_a_result_never_moves_the_list(visit) -> None:
    page = visit("/guide/how-app", 1280, touch=False)
    page.locator("#guide-q").fill("deck")
    page.locator("#guide-results li").first.wait_for()
    page.evaluate(
        """() => { window.pressed = 0; document.querySelector('#guide-results').addEventListener('click',
          e => { if (e.target.closest('a')) window.pressed++; e.preventDefault(); }); }"""
    )
    room = _box(page, "#guide-results")
    for down in range(97, 900, 73):
        page.locator("#guide-results").evaluate("(e, y) => { e.scrollTop = y; }", down)
        redrawn(page)
        link = page.evaluate(
            "([x, y]) => !!document.elementFromPoint(x, y).closest('a')", [room["x"] + 40, room["y"] + 6]
        )
        before = page.evaluate("[document.querySelector('#guide-results').scrollTop, window.pressed]")
        page.mouse.click(room["x"] + 40, room["y"] + 6, delay=40)
        after = page.evaluate("[document.querySelector('#guide-results').scrollTop, window.pressed]")
        assert after == [before[0], before[1] + link], down


@pytest.mark.parametrize(
    ("path", "width"), [("/admin/metrics", 1024), ("/admin/metrics", 390), ("/admin", 1024)]
)
def test_the_words_of_a_tile_with_a_chart_stand_right_under_its_number(visit, path: str, width: int) -> None:
    page = visit(path, width, touch=width < 1000)
    if width < 600:
        page.locator(".glance-lbl").click()
    room = page.locator(".adm .wdg .det:has(> .spark)").evaluate_all(
        """ds => ds.map(d => d.querySelector('.tx').getBoundingClientRect().top
          - d.getBoundingClientRect().top)"""
    )
    assert len(room) >= 2 and max(room) <= 1.5, room


@pytest.mark.parametrize("width", [320, 540, 640, 673, 720])
def test_a_long_member_name_never_widens_activity(site, visit, width: int) -> None:
    server, _, _ = site
    name = "alexandriawinterbournecastellanosvonhohenheim"
    server.db.upsert_user("user-9", email="n@example.test", name=None, preferred_username=name, groups=[])
    server.db.audit("card_added", sub="user-9", detail={"count": 3})
    page = visit("/admin/activity", width, touch=False)
    page.evaluate(ROOT_200)
    redrawn(page)
    assert page.locator(".act-table .c-who", has_text=name).count()
    assert page.evaluate("document.documentElement.scrollWidth") <= width


@pytest.mark.parametrize("width", [768, 834, 1280])
def test_a_tool_name_in_the_guide_table_stays_on_one_line(visit, width: int) -> None:
    page = visit("/guide/ref-tools", width, touch=False)
    page.evaluate("document.querySelectorAll('details').forEach(d => { d.open = true; })")
    redrawn(page)
    broken = page.locator("#adv-tools td code").evaluate_all(
        """cs => cs.filter(c => c.getBoundingClientRect().height
          > 1.8 * parseFloat(getComputedStyle(c).lineHeight || 20)).map(c => c.textContent)"""
    )
    assert page.locator("#adv-tools td code").count() > 20
    assert broken == []
