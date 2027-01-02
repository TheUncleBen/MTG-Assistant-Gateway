from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import pytest

from mtg_gateway.admin import speed_log

from . import test_overflow_sweep_browser as sweep
from .kept_browser import borrowed, one_browser  # noqa: F401
from .test_admin_pages import seed
from .test_cardsearch_browser import _chromium, _page
from .test_text_zoom_browser import ROOT_200
from .ui_matrix import DISPLAYS
from .waits import open_page, poll, redrawn, resize

pytest.importorskip("playwright")

PHONE, APP, F600, F673, F720, F800, F884, BETWEEN, OPEN, LAPTOP = (
    360,
    412,
    600,
    673,
    720,
    800,
    884,
    940,
    984,
    1280,
)

BOXES = """(all, sel) => all.filter(e => e.getClientRects().length).map(e => {
  const r = e.getBoundingClientRect();
  return {x: r.left, y: r.top + scrollY, w: r.width, h: r.height, r: r.right, b: r.bottom + scrollY,
    t: (e.textContent || '').trim()};
})"""


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Any]:
    make = contextmanager(sweep.server._get_wrapped_function())
    with make(tmp_path_factory.mktemp("g7")) as s:
        sid, _ = sweep._seed(s)
        s.app.state.gateway.decks.archidekt_budget.per_window = 100_000
        seed(s)
        now = int(time.time())
        with s.db.tx() as c:
            for ago, sub, client, event, detail in (
                (60, "user-1", "claude-app", "proposal_created", {"proposal_id": "p1", "deck_id": "42"}),
                (70, "user-1", "claude-app", "report_created", {"report_id": "r1", "deck_id": "42"}),
                (3700, "user-1", None, "report_created", {"report_id": "r1", "deck_id": "42"}),
                (90000, "user-1", None, "proposal_failed", {"proposal_id": "p8", "error": "rate_limited"}),
                (400000, "user-1", "claude-app", "proposal_rejected", {"proposal_id": "p7"}),
            ):
                c.execute(
                    "INSERT INTO audit_log (at, sub, client_id, event, detail_json) VALUES (?, ?, ?, ?, ?)",
                    (now - ago, sub, client, event, json.dumps(detail)),
                )
        yield s, sid


@pytest.fixture(scope="module", params=["light", "dark"])
def show(site: Any, request: pytest.FixtureRequest) -> Iterator[Callable[..., Any]]:
    s, sid = site
    with borrowed() as p:
        browser, page, errors = _page(p, s, sid, LAPTOP, request.param, _chromium())

        def go(path: str, width: int, large: bool = False) -> Any:
            resize(page, {"width": width, "height": 900})
            open_page(page, f"{s.base}{path}")
            if large:
                page.evaluate(ROOT_200)
            redrawn(page)
            redrawn(page)
            return page

        yield go
        browser.close()
    assert errors == []


def boxes(page: Any, selector: str) -> list[dict[str, Any]]:
    return page.eval_on_selector_all(selector, BOXES)


def lines(items: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    out: list[list[dict[str, Any]]] = []
    for it in sorted(items, key=lambda i: (round(i["y"]), i["x"])):
        if out and abs(out[-1][0]["y"] - it["y"]) <= 2:
            out[-1].append(it)
        else:
            out.append([it])
    return out


def same_widths(items: list[dict[str, Any]]) -> None:
    assert items
    for line in lines(items):
        widths = [i["w"] for i in line]
        assert max(widths) - min(widths) <= 1.5, [(i["t"][:20], round(i["w"])) for i in line]


@pytest.mark.parametrize("width,large", [(F720, False), (F720, True), (PHONE, False)])
def test_the_overviews_cards_stand_at_one_distance(show: Any, width: int, large: bool) -> None:
    cards = sorted(boxes(show("/admin", width, large), ".ao .ui-card"), key=lambda c: c["y"])
    gaps = [round(b["y"] - a["b"]) for a, b in zip(cards, cards[1:], strict=False)]
    assert len(gaps) > 1 and max(gaps) - min(gaps) <= 1, gaps


def test_count_and_share_are_told_apart_in_a_narrow_row(show: Any) -> None:
    apart = show("/admin/metrics", PHONE).evaluate(
        """() => { const r = [...document.querySelectorAll('.am .mrow .sm-only')]
            .filter(e => e.getClientRects().length)[0];
          const n = r.querySelector('.am-n').getBoundingClientRect();
          const s = [...r.querySelectorAll('.muted')].filter(e => e.textContent.trim() === 'Share')[0]
            .getBoundingClientRect();
          return [s.left - n.right, s.top - n.top]; }"""
    )
    assert apart[0] >= 10 or apart[1] > 5, apart


@pytest.mark.parametrize("width,large", [(F600, False), (LAPTOP, False), (LAPTOP, True)])
def test_a_members_panel_has_buttons_of_one_width(show: Any, width: int, large: bool) -> None:
    page = show("/admin/users?open=user-1", width, large)
    same_widths(boxes(page, ".ui-drawer form.ui-actions > :is(button,.btn)"))


def test_a_members_labels_have_one_gap(show: Any) -> None:
    found = []
    for width in (F600, LAPTOP):
        found += show("/admin/users", width).evaluate(
            """() => [...document.querySelectorAll('.au .mem .ui-lbl + .ui-lbl')].map(e => {
              const a = e.previousElementSibling.getBoundingClientRect(), b = e.getBoundingClientRect();
              return b.width && Math.abs(a.top - b.top) < 2 ? Math.round(b.left - a.right) : null;
            }).filter(x => x !== null)"""
        )
    assert found and max(found) - min(found) <= 1, found


@pytest.mark.parametrize(
    "path,row,width,large",
    [
        ("/admin/users", ".au .mem", PHONE, False),
        ("/admin/users", ".au .mem", PHONE, True),
        ("/admin/users", ".au .mem", APP, True),
        ("/admin/models", ".amo .model", PHONE, True),
        ("/admin/models", ".amo .model", APP, True),
    ],
)
def test_the_menu_dots_stand_at_the_name_on_a_phone(
    show: Any, path: str, row: str, width: int, large: bool
) -> None:
    page = show(path, width, large)
    for name, dots in zip(
        boxes(page, f"{row} .title .t"), boxes(page, f"{row} :is(.kebab,.act > *:last-child)"), strict=False
    ):
        if page.locator(f"{row}.name-over .title .t", has_text=name["t"]).count():
            assert name["b"] - 2 <= dots["y"] <= name["b"] + 28, name["t"]
            continue
        assert dots["y"] <= name["y"] + 14 * (2 if large else 1) and dots["x"] >= name["r"] - 2, name["t"]


@pytest.mark.parametrize("views", [0, 12])
def test_two_quiet_notes_under_each_other_have_one_size(
    show: Any, monkeypatch: pytest.MonkeyPatch, views: int
) -> None:
    quick = {"since": time.time(), "views": views, "slow": 0, "pacer": 0.0, "archidekt": 0.0}
    monkeypatch.setattr(speed_log, "summary", lambda now: {**quick, "failures": 0, "routes": []})
    sizes = show("/admin", LAPTOP).evaluate(
        "() => [...document.querySelectorAll('#speed p.muted')].map(p => getComputedStyle(p).fontSize)"
    )
    assert len(sizes) == 2 and len(set(sizes)) == 1, sizes


@pytest.mark.parametrize("width,large", [(LAPTOP, False), (OPEN, False)])
def test_a_settings_switch_ends_where_the_fields_end(show: Any, width: int, large: bool) -> None:
    page = show("/admin/settings", width, large)
    track = boxes(page, "#s-row-update_check .track")[0]
    field = boxes(page, "#s-row-backup_keep_days .ui-unit")[0]
    assert abs(track["r"] - field["r"]) <= 1


@pytest.mark.parametrize("width", [APP, F673, LAPTOP])
def test_no_line_sticks_to_the_sentence_under_a_settings_heading(show: Any, width: int) -> None:
    page = show("/admin/settings", width)
    tops = page.evaluate(
        """() => [...document.querySelectorAll('section form')].map(f => f.querySelector('.set-row'))
          .filter(Boolean).map(r => getComputedStyle(r).borderTopWidth)"""
    )
    assert len(tops) > 3 and set(tops) == {"0px"}


def test_the_arrow_of_a_mode_stands_beside_its_name_in_the_app(show: Any) -> None:
    page = show("/admin/settings", APP, True)
    rows = page.evaluate(
        """() => [...document.querySelectorAll('#g-approvals .mode-opt')].slice(0, 3).map(e =>
          e.querySelector('summary').getBoundingClientRect().top - e.getBoundingClientRect().top)"""
    )
    assert len(rows) == 3 and max(rows) < 40, rows


def test_the_backup_switch_stands_close_to_its_words(show: Any) -> None:
    page = show("/admin/settings", APP, True)
    label = boxes(page, "#l-archidekt_backups")[0]
    track = boxes(page, "#s-row-archidekt_backups .track")[0]
    words = boxes(page, "#h-archidekt_backups")[0]
    beside = track["x"] >= label["r"] and track["y"] < label["b"] and track["b"] > label["y"]
    under = 0 <= track["y"] - label["b"] < 28
    assert beside or under, (label, track)
    assert words["y"] - (max(track["b"], label["b"])) < 28, (label, track, words)


NARROW = [(F600, False), (F673, False), (F600, True), (F673, True)]


@pytest.mark.parametrize("path", ["/activity", "/admin/activity"])
@pytest.mark.parametrize("width,large", NARROW)
def test_time_detail_and_app_keep_their_places_from_row_to_row(
    show: Any, path: str, width: int, large: bool
) -> None:
    page = show(path, width, large)
    rows = page.evaluate(
        """() => [...document.querySelectorAll('.act-table .tr.ev')].map(r => {
          const at = s => { const e = r.querySelector(':scope > ' + s);
            const on = e && e.getClientRects().length && e.textContent.trim();
            return on ? e.getBoundingClientRect() : null; };
          const w = at('.c-when'), d = at('.c-det'), a = at('.c-app'), b = r.getBoundingClientRect();
          return {right: w && Math.round(b.right - w.right), left: w && Math.round(w.left - b.left),
            detail: d && Math.round(d.left - b.left), app: a && d && Math.abs(a.top - d.top) < 9
              ? a.left >= d.left + d.width - 1 : null,
            size: w && parseFloat(getComputedStyle(r.querySelector('.c-when .ui-when') ||
              r.querySelector('.c-when')).fontSize),
            other: Math.max(...['.c-det', '.c-who', '.c-app .nm'].map(s => r.querySelector(s))
              .filter(e => e && e.getClientRects().length)
              .map(e => parseFloat(getComputedStyle(e).fontSize)))};
        })"""
    )
    assert len(rows) > 2
    assert len({r["right"] for r in rows}) == 1 or len({r["left"] for r in rows}) == 1, rows
    assert len({r["detail"] for r in rows if r["detail"] is not None}) <= 1, rows
    assert all(r["app"] in (None, True) for r in rows), rows
    assert all(r["size"] <= max(q["other"] for q in rows) + 0.5 for r in rows), rows


def test_an_event_without_an_app_shows_a_dash_only_under_the_heading(show: Any) -> None:
    for width, shown in ((LAPTOP, True), (F600, False)):
        dashes = show("/admin/activity", width).locator(".act-table .c-app .dash")
        assert dashes.count() and dashes.first.is_visible() is shown


@pytest.mark.parametrize("width", [F673, F884, BETWEEN])
def test_the_time_of_an_entry_in_history_shares_the_line_of_its_label(show: Any, width: int) -> None:
    page = show("/history", width, True)
    alone = page.evaluate(
        """() => [...document.querySelectorAll('.hy-table .tr .sub')].map(s => {
          const k = [...s.children].filter(e => e.getClientRects().length).map(e => {
            const r = document.createRange(); r.selectNodeContents(e); return r.getBoundingClientRect(); });
          const last = k[k.length - 1], first = k[0];
          if (k.length < 2 || Math.abs(first.top - last.top) < 9) return 0;
          return s.getBoundingClientRect().width - k.reduce((n, r) => n + r.width, 0);
        })"""
    )
    assert alone and max(alone) < 60, alone


def test_the_member_picture_stands_beside_the_name_at_600(show: Any) -> None:
    page = show("/account", F600, True)
    top = page.evaluate(
        """() => { const y = document.querySelector('.yhub .yme'), w = y.querySelector('.who'),
          i = y.querySelector('img,svg,.avatar,[class*=pic]');
          return [i.getBoundingClientRect().bottom, w.getBoundingClientRect().top]; }"""
    )
    assert top[1] < top[0], top


REPORT = "/history/reports/r1"


@pytest.mark.parametrize(
    "width,large",
    [(F600, False), (F673, False), (F720, False), (F800, False), (F673, True), (OPEN, True), (LAPTOP, True)],
)
def test_the_buttons_of_a_reports_head_have_one_width(show: Any, width: int, large: bool) -> None:
    page = show(REPORT, width, large)
    found = boxes(page, ".rv-page .rv-acts > :not(.sr-only)")
    assert len(found) == 3
    same_widths(found)
    edge = max(i["r"] for i in boxes(page, ".rv-page .rv-w"))
    assert all(i["r"] <= edge + 1 for i in found)


@pytest.mark.parametrize("width,large", [(BETWEEN, False), (OPEN, False), (LAPTOP, True)])
def test_the_numbers_under_the_bar_stand_at_one_height(show: Any, width: int, large: bool) -> None:
    found = boxes(show(REPORT, width, large), ".ig-sum .ig-list .ve")
    assert len(found) == 3 and len(lines(found)) == 1, found


@pytest.mark.parametrize("width", [F884, BETWEEN, OPEN, LAPTOP])
def test_a_wider_screen_never_has_fewer_number_tiles_in_a_row(show: Any, width: int) -> None:
    assert len(lines(boxes(show(REPORT, width, True), ".rv-page .rv-w > .wdg"))[0]) >= 2


@pytest.mark.parametrize("width", [PHONE, APP, F673])
def test_the_line_before_details_is_one_block(show: Any, width: int) -> None:
    page = show(REPORT, width, True)
    words = boxes(page, ".rv-page .ig-meta .n")
    knobs = boxes(page, ".rv-page .ig-meta .disc")
    assert words and len(words) == len(knobs)
    for a, b in zip(words, knobs, strict=True):
        assert a["h"] / max(1, round(a["h"] / 34)) < 40
        assert b["y"] >= a["b"] - 1 or b["x"] >= a["r"] - 1


@pytest.mark.parametrize("width,large", [(F600, False), (F884, True), (LAPTOP, True)])
def test_the_last_statistic_reaches_the_end_of_its_row(show: Any, width: int, large: bool) -> None:
    rows = lines(boxes(show(REPORT, width, large), ".rv-dstats .tile"))
    assert len(rows) == 2 and abs(rows[0][-1]["r"] - rows[1][-1]["r"]) <= 1


def test_who_and_when_stay_together_in_the_list_of_reports(show: Any) -> None:
    page = show("/reports", APP)
    pairs = page.evaluate(
        """() => [...document.querySelectorAll('.rp-t .tr .sub')].map(s => {
          const a = s.querySelector('.ui-app'), w = s.querySelector('.ui-when');
          return a && w ? Math.abs(a.getBoundingClientRect().top - w.getBoundingClientRect().top) : 0; })"""
    )
    assert pairs and max(pairs) < 8, pairs


@pytest.mark.parametrize("width", [F600, F800, LAPTOP])
def test_a_reports_tile_has_buttons_of_one_width(show: Any, width: int) -> None:
    page = show("/reports", width)
    both = [b for b in boxes(page, ".wdg .go .btn") if b["t"] in ("Open report", "Deck trend")]
    assert len(both) == 2
    same_widths(both)


@pytest.mark.parametrize("width", [F600, F673, LAPTOP])
def test_an_opened_card_models_buttons_have_one_width(show: Any, width: int) -> None:
    page = show("/history/models", width)
    page.locator(".mm-item summary").first.click()
    redrawn(page)
    redrawn(page)
    found = boxes(page, ".mm-acts .btn")
    assert len(found) >= 3
    same_widths(found[:3])
    spare = page.evaluate(
        """() => { const b = document.querySelector('.mm-acts .btn'), r = document.createRange();
          r.selectNodeContents(b);
          return b.getBoundingClientRect().width - r.getBoundingClientRect().width; }"""
    )
    assert spare >= 26


def test_the_two_lists_of_card_models_start_at_one_edge(show: Any) -> None:
    page = show("/history/models", LAPTOP)
    starts = page.evaluate(
        """() => ['.mm-q summary', '.mm-item .nm'].map(s => { const r = document.createRange();
          r.selectNodeContents(document.querySelector(s)); return r.getClientRects()[0].left; })"""
    )
    assert abs(starts[0] - starts[1]) <= 1, starts


def test_every_card_models_menu_stands_at_one_edge_on_a_phone(show: Any) -> None:
    page = show("/history/models", PHONE, True)
    edges = {round(b["r"]) for b in boxes(page, ".mm-item > .kebab")}
    assert len(edges) == 1, edges


@pytest.mark.parametrize("width", [PHONE, 412, F673, BETWEEN, LAPTOP])
@pytest.mark.parametrize("large", [False, True])
def test_a_waiting_changes_tick_box_stands_at_its_first_line_or_level_with_its_buttons(
    show: Any, width: int, large: bool
) -> None:
    page = show("/proposals", width, large)
    far = page.evaluate(
        """() => [...document.querySelectorAll('.pr-table .tr')].filter(r => r.querySelector('.chk input') &&
          r.querySelector('.title .t')).map(r => {
            const i = r.querySelector('.chk input').getBoundingClientRect();
            const a = r.querySelector('.act').getBoundingClientRect();
            const w = r.querySelector('.title').getBoundingClientRect(), by = a.top >= w.bottom - 4 ? w : a;
            if (innerWidth >= 600) return Math.abs((i.top + i.bottom) / 2 - (by.top + by.bottom) / 2);
            const q = document.createRange(); q.selectNodeContents(r.querySelector('.title .t'));
            const l = [...q.getClientRects()].filter(x => x.height > 8)[0];
            return Math.abs((i.top + i.bottom) / 2 - (l.top + l.bottom) / 2); })"""
    )
    assert far and max(far) <= 3, far


def test_the_numbers_unit_stays_with_it_in_the_tile_of_last_changes(show: Any) -> None:
    page = show("/proposals", LAPTOP)
    sent = page.request.get(page.url).text()
    words = re.search(r"last applied (.{0,14})", sent)
    assert words and "\xa0" in words[1].split(" to ")[0], words


def test_the_profiles_labels_stand_close_to_their_words(show: Any) -> None:
    page = show("/account/details/profile", LAPTOP)
    gaps = page.evaluate(
        """() => [...document.querySelectorAll('.acc .ui-row .lab > label')].map(l =>
          getComputedStyle(l).marginBottom)"""
    )
    assert set(gaps) <= {"0px"}


def test_a_picture_is_named_before_it_is_chosen(show: Any) -> None:
    page = show("/account/details/profile", APP)
    named = page.evaluate(
        """() => { const at = (r) => r.querySelector('#pr-use') ? r : [...r.querySelectorAll('template')]
            .map(t => at(t.content)).filter(Boolean)[0];
          const r = at(document), id = r && r.querySelector('#pr-use').getAttribute('aria-describedby');
          return id ? r.querySelector('#' + id).textContent : ''; }"""
    )
    assert named == "No picture chosen yet"


@contextmanager
def on_display(site: Any, key: str, path: str, large: bool = False) -> Iterator[Any]:
    s, sid = site
    with borrowed() as p:
        browser = p.chromium.launch(executable_path=_chromium(), args=["--no-sandbox"])
        ctx = browser.new_context(**next(d for d in DISPLAYS if d.key == key).context())
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": s.base}])
        page = ctx.new_page()
        open_page(page, f"{s.base}{path}")
        if large:
            page.evaluate(ROOT_200)
        redrawn(page)
        redrawn(page)
        yield page
        browser.close()


@pytest.mark.parametrize("key,large", [("app", False), ("fold-673", False), ("fold-720", True)])
def test_no_line_sticks_to_the_sentence_when_save_is_on_top(site: Any, key: str, large: bool) -> None:
    with on_display(site, key, "/admin/settings", large) as page:
        tops = page.evaluate(
            """() => [...document.querySelectorAll('section form')].map(f => f.querySelector('.set-row'))
              .filter(Boolean).map(r => getComputedStyle(r).borderTopWidth)"""
        )
        assert len(tops) > 3 and set(tops) == {"0px"}


def test_a_reports_tile_has_buttons_of_one_width_on_an_open_fold(site: Any) -> None:
    with on_display(site, "fold-800", "/reports") as page:
        both = [b for b in boxes(page, ".wdg .go .btn") if b["t"] in ("Open report", "Deck trend")]
        assert len(both) == 2
        same_widths(both)


def test_every_save_of_the_settings_stands_beside_its_heading_in_the_app(site: Any) -> None:
    for key in ("app", "fold-cover"):
        with on_display(site, key, "/admin/settings") as page:
            rows = page.evaluate(
                """() => [...document.querySelectorAll('.save-head')].map(h => {
                  const t = h.firstElementChild.getBoundingClientRect();
                  const b = h.querySelector('button').getBoundingClientRect();
                  return [b.top < t.bottom && b.bottom > t.top && b.left >= t.right,
                          Math.round(b.right)]; })"""
            )
            assert len(rows) > 6 and len({r[1] for r in rows}) == 1 and all(r[0] for r in rows), (key, rows)
            pacing = page.get_by_role("button", name="Save Archidekt and Scryfall pacing", exact=True)
            assert pacing.count() == 1


@pytest.mark.parametrize("path,box", [("archidekt", "#archidekt"), ("choices", "#choices")])
def test_a_lone_button_of_the_account_keeps_its_own_width_on_a_phone(show: Any, path: str, box: str) -> None:
    page = show(f"/account/details/{path}", PHONE)
    room, button = page.evaluate(
        """s => { const c = document.querySelector(s), b = c.querySelector('.ui-actions .btn');
          const e = getComputedStyle(c), r = c.getBoundingClientRect(), q = b.getBoundingClientRect();
          return [[r.left + parseFloat(e.paddingLeft), r.right - parseFloat(e.paddingRight)],
                  [q.left, q.right]]; }""",
        box,
    )
    assert button[0] > room[0] + 40 and abs(button[1] - room[1]) < 3, (room, button)


def test_the_picture_of_the_gateways_name_has_the_colour_of_the_others(show: Any) -> None:
    fills = show("/account/details", LAPTOP).evaluate(
        """() => [...document.querySelectorAll('.ygrp .yrow')].filter(r =>
          r.textContent.includes('Gateway name')).map(r => r.querySelector('svg').innerHTML.includes('#'))"""
    )
    assert fills == [False]


@pytest.mark.parametrize("width", [360, 412, 600])
def test_every_label_of_an_event_stands_over_its_value_and_the_member_comes_first(
    show: Any, width: int
) -> None:
    rows = show("/admin/activity", width, True).evaluate(
        """() => [...document.querySelectorAll('.act-table .tr.ev')].map(r => [...r.querySelectorAll('.cel')]
          .filter(c => c.getClientRects().length).map(c => { 
            const l = c.querySelector('.cl'), v = c.querySelector('.cv');
            return [l.textContent, v.getBoundingClientRect().top >= l.getBoundingClientRect().bottom - 2,
                    c.getBoundingClientRect().top]; }).sort((a, b) => a[2] - b[2]))"""
    )
    assert len(rows) > 4
    for row in rows:
        assert row[0][0] == "Member" and all(c[1] for c in row), row


def test_the_overviews_panels_stand_in_line_with_its_tiles(show: Any) -> None:
    gaps = show("/admin", LAPTOP, True).evaluate(
        """() => [document.querySelector('.ao .ui-widgets'), document.querySelector('.ao .ao-cols')]
          .map(e => getComputedStyle(e).columnGap)"""
    )
    assert gaps[0] == gaps[1]


@pytest.mark.parametrize("width", [900, 940, 984, 1100])
def test_two_buttons_of_a_metrics_tile_share_one_line(show: Any, width: int) -> None:
    pairs = show("/admin/metrics", width).evaluate(
        """() => [...document.querySelectorAll('.am .wdg .go')].filter(g => g.children.length === 2)
          .map(g => [...g.children].map(b => b.getBoundingClientRect().top))"""
    )
    assert pairs and all(a == b for a, b in pairs), pairs


def test_a_members_archidekt_name_has_the_size_of_its_line(show: Any) -> None:
    sizes = show("/admin/users", 673, True).evaluate(
        """() => [...document.querySelectorAll('.au .tr.mem .cel .arch .u')]
          .filter(e => e.getClientRects().length)
          .map(e => [e, e.closest('.cel')].map(x => getComputedStyle(x).fontSize))"""
    )
    assert sizes and all(a == b for a, b in sizes), sizes


ORDER = """() => [...document.querySelectorAll('.act-table .tr.ev')].map(r => [...r.querySelectorAll('.cel')]
  .filter(c => c.getClientRects().length && !c.matches('.c-btns'))
  .map(c => [c.className.match(/c-[a-z]+/)[0], c.getBoundingClientRect()])
  .sort((a, b) => Math.abs(a[1].top - b[1].top) > 12 ? a[1].top - b[1].top : a[1].left - b[1].left)
  .map(c => c[0]))"""


@pytest.mark.parametrize("path", ["/activity", "/admin/activity"])
@pytest.mark.parametrize("width", [PHONE, 600, F673, LAPTOP])
def test_the_facts_of_an_event_have_one_order_with_large_text(show: Any, path: str, width: int) -> None:
    want = ["c-who", "c-when", "c-app", "c-det"]
    for got in show(path, width, True).evaluate(ORDER):
        assert got == [c for c in want if c in got], got


@pytest.mark.parametrize("width", [600, 673, 834, 884])
def test_the_time_of_a_proposal_shares_the_line_of_its_label(show: Any, width: int) -> None:
    alone = show("/proposals", width, True).evaluate(
        """() => [...document.querySelectorAll('.pr-table .tr .sub')].map(s => {
          const w = s.querySelector('.ui-when'); if (!w || !w.getClientRects().length) return 0;
          const q = document.createRange(); q.selectNodeContents(w);
          const r = [...q.getClientRects()][0], box = s.getBoundingClientRect();
          const before = [...s.children].filter(c => c !== w && c.getClientRects().length &&
            (c.compareDocumentPosition(w) & 4)).pop();
          if (!before) return 0;
          const b = [...before.getClientRects()].pop();
          return r.top > b.bottom - 4 &&
            b.right + q.getBoundingClientRect().width + 24 < box.right ? 1 : 0; })"""
    )
    assert alone and sum(alone) == 0, alone


@pytest.mark.parametrize("width", [884, 984])
def test_the_buttons_of_a_metrics_tile_never_stack_beside_an_empty_one(show: Any, width: int) -> None:
    lines = show("/admin/metrics", width, True).evaluate(
        """() => [...document.querySelectorAll('.am .wdg .go')].map(g =>
          new Set([...g.querySelectorAll('a')].map(b => Math.round(b.getBoundingClientRect().top))).size)"""
    )
    assert lines and max(lines) == 1, lines


def test_every_save_of_the_settings_is_one_piece_of_text(show: Any) -> None:
    for width, large in ((LAPTOP, False), (PHONE, True)):
        parts = show("/admin/settings", width, large).evaluate(
            """() => [...document.querySelectorAll('.set-save .primary')].map(b =>
              [...b.children].filter(c => c.getClientRects().length).length
              + [...b.childNodes].filter(n => n.nodeType === 3 && n.data.trim()).length)"""
        )
        assert parts and set(parts) == {1}, parts


def test_a_long_save_of_the_settings_takes_its_short_words(show: Any) -> None:
    page = show("/admin/settings", PHONE, True)
    poll(page, lambda: page.locator(".set-save .sw-s", has_text="Save pacing").count() == 1)
    assert page.locator(".set-save .sw-s", has_text="Save pacing").count() == 1


def test_the_facts_of_a_member_stand_apart_in_a_narrow_row(show: Any) -> None:
    gaps = show("/admin/users", PHONE).evaluate(
        """() => [...document.querySelectorAll('.au .tr.mem .sub')].flatMap(s => {
          const a = s.querySelector('.arch'), b = a && a.nextElementSibling;
          if (!b) return []; const p = a.getBoundingClientRect(), q = b.getBoundingClientRect();
          return Math.abs(p.top - q.top) < 12 ? [q.left - p.right] : []; })"""
    )
    assert gaps and min(gaps) >= 7, gaps


def test_an_opened_card_model_keeps_the_width_of_a_small_page(show: Any) -> None:
    page = show("/history/models", 340, True)
    page.evaluate("() => document.querySelectorAll('.mm-item details').forEach(d => { d.open = true; })")
    redrawn(page)
    assert page.evaluate("document.documentElement.scrollWidth") == 340


@pytest.mark.parametrize("width", [PHONE, F673, 834])
def test_no_save_of_the_settings_is_wider_than_its_words(show: Any, width: int) -> None:
    page = show("/admin/settings", width, True)
    poll(page, lambda: page.locator(".set-save .sw-s").count() == (1 if width < 800 else 0))
    grown = page.evaluate(
        """() => [...document.querySelectorAll('.set-save .primary')].filter(b => b.getClientRects().length)
          .map(b => { const was = b.getBoundingClientRect().width; b.style.flex = 'none';
            const own = b.getBoundingClientRect().width; b.style.flex = '';
            return Math.round(was - own); })"""
    )
    assert grown and max(grown) <= 1, grown


def test_an_opened_card_model_fits_its_frame_without_scripts(site: Any) -> None:
    s, sid = site
    with borrowed() as p:
        browser = p.chromium.launch(executable_path=_chromium(), args=["--no-sandbox"])
        for width in (PHONE, LAPTOP):
            ctx = browser.new_context(java_script_enabled=False, viewport={"width": width, "height": 900})
            ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": s.base}])
            page = ctx.new_page()
            open_page(page, f"{s.base}/history/models")
            item = page.locator(".mm-item").first
            item.locator("summary").first.click()
            frame, remove = item.bounding_box(), item.locator(".mm-rm").bounding_box()
            assert remove["x"] + remove["width"] <= frame["x"] + frame["width"], width
            assert not item.locator(".mm-acts > button:visible, .kebab:visible").count(), width
            ctx.close()
        browser.close()


DETAILS_LINES = """() => [...document.querySelectorAll('.rv-page .ig-info > summary')]
  .filter(s => s.getClientRects().length).map(s => {
    const n = s.querySelector('.n'), d = s.querySelector('.disc'), b = e => e.getBoundingClientRect();
    const words = document.createRange(); words.selectNodeContents(n);
    const tops = new Set([...words.getClientRects()].map(r => Math.round(r.top)));
    const probe = n.cloneNode(true);
    probe.style.cssText = 'position:absolute;visibility:hidden;white-space:nowrap;width:max-content';
    n.parentElement.append(probe);
    const gap = parseFloat(getComputedStyle(n.parentElement).columnGap);
    const need = b(probe).width + gap + b(d).width;
    probe.remove();
    return {below: b(d).top >= b(n).bottom - 3, lines: tops.size, wide: b(n).width / b(s).width,
      fits: need <= b(s).width + 1, inside: b(d).right <= b(s).right + 1}; })"""


@pytest.mark.parametrize("width", [320, PHONE, 412, 600, F673, 720, F884, OPEN])
@pytest.mark.parametrize("large", [False, True])
def test_a_count_without_room_beside_details_has_its_own_line_in_every_row(
    show: Any, width: int, large: bool
) -> None:
    page = show(REPORT, width, large)
    below = len(page.evaluate(DETAILS_LINES)) and not all(r["fits"] for r in page.evaluate(DETAILS_LINES))
    poll(page, lambda: {r["below"] for r in page.evaluate(DETAILS_LINES)} == {below})
    rows = page.evaluate(DETAILS_LINES)
    assert len(rows) >= 3 and all(r["inside"] for r in rows), rows
    if below:
        assert all(r["wide"] > 0.99 for r in rows), rows
    else:
        assert all(r["lines"] == 1 for r in rows), rows
