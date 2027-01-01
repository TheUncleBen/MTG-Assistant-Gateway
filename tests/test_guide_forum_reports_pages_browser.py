from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from typing import Any

import pytest

from .test_forum_page import _contest
from .test_history_page import seed_history, store_report
from .test_kept_binder_hub_browser import box, boxes, build, chromium, opener, serving, sign_in
from .waits import frame, settled

pytest.importorskip("playwright")

__all__ = ["chromium"]

OLD = "rep_old"
NEW = "rep_new"
REPORT = f"/history/reports/{NEW}"
SCREENS = [(360, 100), (360, 200), (412, 200), (600, 200), (673, 100), (1280, 100), (1280, 200)]
LINES = """(sel) => [...document.querySelectorAll(sel)].map(e => {
  const r = document.createRange(); r.selectNodeContents(e);
  const w = [...r.getClientRects()].filter(x => x.width > 1).sort((a, b) => a.top - b.top);
  let n = 0, end = -1; for (const x of w) { if (x.top >= end - 2) n++; end = Math.max(end, x.bottom); }
  return n; })"""


@pytest.fixture(scope="module")
def at(chromium: Any, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Callable[..., Any]]:
    s = build(tmp_path_factory.mktemp("pages_of_package"))
    _contest(s.ark)
    with serving(s):
        sid = sign_in(s)
        now = int(time.time())
        seed_history(s.db, "user-1", now=now)
        store_report(s.db, "user-1", NEW, taken_at=now - 200)
        store_report(s.db, "user-1", OLD, deck_id="43", deck_name="Reap the Tides", taken_at=now - 90000)
        yield opener(chromium, s, sid)


def _mid(b: dict[str, float]) -> float:
    return (b["y"] + b["b"]) / 2


@pytest.mark.parametrize("zoom", [100, 200])
@pytest.mark.parametrize("width", [360, 600, 673, 1280, 1920])
def test_the_reports_row_of_chips_can_be_pressed_after_scrolling(
    at: Callable[..., Any], width: int, zoom: int
) -> None:
    with at(REPORT, width, zoom=zoom) as page:
        page.evaluate(
            "() => { const j = document.querySelector('.rv-jump');"
            " scrollTo(0, j.getBoundingClientRect().top + scrollY + 900); }"
        )
        settled(page)
        hit = page.evaluate(
            "() => { const c = document.querySelector('.rv-jump .ui-chip'), r = c.getBoundingClientRect();"
            " return c.contains(document.elementFromPoint(r.left + r.width / 2, r.top + 4)); }"
        )
        assert hit


@pytest.mark.parametrize("width,zoom", SCREENS)
def test_a_mana_curve_bar_is_as_high_as_its_share(at: Callable[..., Any], width: int, zoom: int) -> None:
    with at(REPORT, width, zoom=zoom) as page:
        got = page.evaluate(
            "() => [...document.querySelectorAll('.bars .bar')].map(b => ["
            "Number(b.querySelector('b').textContent),"
            " b.querySelector('span i').getBoundingClientRect().height])"
        )
        assert len(got) >= 8
        top, high = max(got)
        assert high > 20
        for n, h in got:
            assert abs(h - high * n / top) <= 1.6, (n, h, got)


def test_a_reports_chip_has_its_sections_name(at: Callable[..., Any]) -> None:
    with at(REPORT, 1280) as page:
        for chip in page.locator(".rv-jump a.ui-chip").all():
            target = chip.get_attribute("href")
            if target != "#rv-model":
                continue
            name = chip.evaluate("c => c.firstChild.textContent").strip()
            assert page.locator(f"{target} h2").first.inner_text().startswith(name), name
            return
        raise AssertionError("no chip for what the solo test leaves out")


@pytest.mark.parametrize("width,zoom", [(360, 100), (673, 100), (984, 100), (1280, 100), (1280, 200)])
def test_every_report_row_shows_its_status(at: Callable[..., Any], width: int, zoom: int) -> None:
    with at("/reports", width, zoom=zoom) as page:
        rows = page.locator(".rp-t .tr:has(.title)")
        assert rows.count() == 2
        for row in rows.all():
            state = row.locator(".stin")
            assert state.is_visible() and state.inner_text().strip()
            name, tag = row.locator(".t a").bounding_box(), state.bounding_box()
            if tag["y"] >= name["y"] + name["height"] - 2:
                assert abs(tag["x"] - name["x"]) <= 1, (name, tag)


def test_without_a_change_a_decks_turn_ends_at_the_tiles_edge(at: Callable[..., Any]) -> None:
    with at("/reports", 1280) as page:
        ends = [b["r"] for b in boxes(page, ".kd-trend li b")]
        assert ends and all(abs(box(page, ".kd-trend")["r"] - e) <= 2 for e in ends), ends


@pytest.mark.parametrize("width,zoom", [(600, 200), (884, 200), (1280, 100)])
def test_the_forge_tile_keeps_each_number_with_its_word(
    at: Callable[..., Any], width: int, zoom: int
) -> None:
    with at("/reports", width, zoom=zoom) as page:
        pairs = page.locator(".wdg .big .as-one", has_text="ing")
        assert ["".join(t.split()) for t in pairs.all_inner_texts()] == ["0playing", "0waiting"]
        gaps = page.evaluate(
            "() => [...document.querySelectorAll('.wdg .big .as-one, .wdg .big:has(> small)')].map(b => {"
            " const r = document.createRange(); r.selectNodeContents(b.firstChild);"
            " const n = r.getBoundingClientRect(), w = b.querySelector('small').getBoundingClientRect();"
            " return w.left >= n.right ? w.left - n.right : null; }).filter(g => g !== null)"
        )
        assert len(gaps) >= 4 and max(gaps) - min(gaps) <= 3 and min(gaps) >= 4, gaps
        assert page.evaluate(LINES, ".wdg .big .as-one") == [1, 1]


@pytest.mark.parametrize("width,zoom", [(360, 100), (360, 200), (600, 200), (1280, 200)])
def test_the_pages_of_the_guide_turn_with_whole_buttons(
    at: Callable[..., Any], width: int, zoom: int
) -> None:
    for topic in ("tut-start", "how-organise", "ref-approval"):
        with at(f"/guide/{topic}", width, zoom=zoom) as page:
            for btn in page.locator(".gturn .btn").all():
                arrow, words = btn.locator("svg").bounding_box(), btn.locator("span").first.bounding_box()
                assert arrow["y"] < words["y"] + words["height"] and words["y"] < arrow["y"] + arrow["height"]
            if page.locator(".gturn .btn").count() == 1:
                row, only = box(page, ".gturn"), box(page, ".gturn .btn")
                assert abs(row["x"] - only["x"]) <= 1 and abs(row["r"] - only["r"]) <= 1, (row, only)


def test_a_part_of_the_guide_wraps_beside_its_icon(at: Callable[..., Any]) -> None:
    with at("/guide/how-organise", 1080, zoom=200) as page:
        parts = page.locator(".gnav .part").all()
        assert len(parts) == 4
        for part in parts:
            icon = part.locator("svg").bounding_box()
            left = part.evaluate(
                "p => { const r = document.createRange(); r.selectNodeContents(p.lastChild);"
                " return Math.min(...[...r.getClientRects()].map(x => x.left)); }"
            )
            assert left >= icon["x"] + icon["width"], part.inner_text()


@pytest.mark.parametrize("path", ["/guide/ref-pages", "/guide/ref-tools", "/guide/ref-syntax"])
@pytest.mark.parametrize("width,zoom", [(360, 200), (673, 100), (834, 100), (1280, 100), (1280, 200)])
def test_a_grey_sample_is_one_box_as_high_as_its_words(
    at: Callable[..., Any], path: str, width: int, zoom: int
) -> None:
    with at(path, width, zoom=zoom) as page:
        cut = page.evaluate(
            "() => [...document.querySelectorAll('.guide code')].filter(c => c.offsetParent).filter(c => {"
            " const r = document.createRange(); r.selectNodeContents(c);"
            " const w = [...r.getClientRects()], b = c.getClientRects();"
            " return b.length !== 1 || w.some(x => x.top < b[0].top - 3 || x.bottom > b[0].bottom + 3); })"
            ".map(c => c.textContent)"
        )
        assert cut == []


def test_a_tip_is_grey_and_only_a_warning_is_orange(at: Callable[..., Any]) -> None:
    with at("/guide/ref-approval", 1280) as page:
        fill = "e => getComputedStyle(e).backgroundColor.match(/[\\d.]+/g).slice(0, 3).map(Number)"
        warn = page.locator(".tip.warn").first.evaluate(fill)
        assert max(warn) - min(warn) > 6
    with at("/guide/tut-start", 1280) as page:
        tip = page.locator(".tip").first.evaluate(fill)
        assert max(tip) - min(tip) <= 6, tip


def test_forum_pages_keep_one_edge_and_whole_labels(at: Callable[..., Any]) -> None:
    with at("/forum/thread/700002", 1280, zoom=200) as page:
        face = box(page, ".fm-post .ph .avatar")
        assert face["w"] >= 60 and face["h"] >= 60
        assert page.locator(".fm .crumbs a svg, .fm .crumbs a").count() >= 1
    with at("/forum", 360, zoom=200) as page:
        room = page.locator(".fm-why .btn").first.evaluate(
            "b => { const e = b.getBoundingClientRect();"
            " const w = [...b.children].filter(c => !c.classList.contains('sr-only') && c.offsetWidth !== 0)"
            ".map(c => c.getBoundingClientRect()).filter(x => x.width > 1); return ["
            "Math.min(...w.map(x => x.left)) - e.left, e.right - Math.max(...w.map(x => x.right))]; }"
        )
        assert abs(room[0] - room[1]) <= 6, room
    with at("/forum/Archidekt/General", 360, zoom=200) as page:
        for name in page.locator(".fm-threads .t:has(.ui-lbl)").all():
            title = name.locator(".nm").bounding_box()
            tag = name.locator(".ui-lbl").first.bounding_box()
            assert tag["y"] < title["y"] + title["height"] or abs(tag["x"] - title["x"]) <= 1, (title, tag)


@pytest.mark.parametrize(
    ("path", "sorts"), [("/forum/Archidekt/General", 1), ("/forum/Archidekt/Deck%20Help", 0)]
)
def test_the_forum_list_has_the_standard_sort_while_it_has_threads(
    at: Callable[..., Any], path: str, sorts: int
) -> None:
    with at(path, 390) as page:
        assert page.locator(".ui-tools .ui-sort select[name=order]").count() == sorts
        assert page.get_by_label("Sort by", exact=True).count() >= sorts


def test_a_list_without_threads_shows_the_empty_state_alone(at: Callable[..., Any]) -> None:
    with at("/forum/Archidekt/General?q=zzzzzz", 390) as page:
        if page.locator(".fm-threads a.tr").count():
            pytest.skip("the test forum answers every search")
        assert page.locator(".ui-empty p.t").inner_text() in ("No thread matches", "No threads here yet")
        assert page.locator(".fm-threads").count() == 0


@pytest.mark.parametrize("width,zoom", [(360, 200), (412, 200), (600, 200), (673, 200)])
def test_pips_and_their_sources_stay_on_one_line(at: Callable[..., Any], width: int, zoom: int) -> None:
    with at(REPORT, width, zoom=zoom) as page:
        rows = page.evaluate(LINES, ".pips .as-one")
        assert rows and set(rows) == {1}, rows


@pytest.mark.parametrize("width,zoom", [(360, 200), (600, 200), (673, 200), (884, 200), (1280, 100)])
def test_what_the_solo_test_leaves_out_has_its_marks_in_line(
    at: Callable[..., Any], width: int, zoom: int
) -> None:
    with at(REPORT, width, zoom=zoom) as page:
        for row in page.locator(".ig-sum .ig-list li, .ig-dis > summary").all():
            if not row.is_visible():
                continue
            group = row.locator(".ve")
            arrow = group.locator("svg")
            if arrow.count():
                number, mark = group.locator(".v").bounding_box(), arrow.first.bounding_box()
                assert abs(number["y"] + number["height"] / 2 - mark["y"] - mark["height"] / 2) <= 3
                assert mark["x"] > number["x"]


@pytest.mark.parametrize("width,zoom", [(1280, 100), (1280, 200)])
def test_a_reports_headings_stand_level_with_their_count(
    at: Callable[..., Any], width: int, zoom: int
) -> None:
    with at(REPORT, width, zoom=zoom) as page:
        frame(page)
        for head in page.locator(".ig-info > summary").all():
            if not head.is_visible() or not head.locator(".disc").count():
                continue
            h, d = head.locator("h3").bounding_box(), head.locator(".disc").bounding_box()
            room = head.bounding_box()["width"] - head.locator(".ig-meta").bounding_box()["width"]
            if h["width"] > room - 40:
                continue
            assert abs(h["y"] + h["height"] / 2 - d["y"] - d["height"] / 2) <= 1.5, (h, d)


@pytest.mark.parametrize("width,zoom", [(360, 100), (360, 200), (1280, 100), (1280, 200)])
def test_every_link_inside_a_report_shows_its_heading(at: Callable[..., Any], width: int, zoom: int) -> None:
    with at(REPORT, width, zoom=zoom) as page:
        targets = page.evaluate(
            "() => [...new Set([...document.querySelectorAll('.rv-page a[href^=\"#\"]')]"
            ".map(a => a.getAttribute('href')))]"
        )
        assert {"#rv-g-unmodeled", "#rv-g-opp", "#rv-g-approx"} <= set(targets), targets
        for target in targets:
            page.evaluate("t => { location.hash = ''; scrollTo(0, 0); location.hash = t; }", target)
            settled(page)
            seen = page.evaluate(
                "t => { const s = document.querySelector(t), h = s.querySelector('h2, h3') || s;"
                " const row = document.querySelector('.rv-jump').getBoundingClientRect();"
                " return h.getBoundingClientRect().top - row.bottom; }",
                target,
            )
            end = page.evaluate("() => scrollY + innerHeight >= document.documentElement.scrollHeight - 2")
            assert 0 <= seen and (end or seen <= 0.6 * zoom), (target, seen)
