# ruff: noqa: E501
from __future__ import annotations

import pytest

from mtg_gateway import history_view, report_page

from . import ui_matrix as M
from .test_fix_round_pages_browser import BROWSER_TEXT, _browser, _skip_without_chromium
from .test_lists_page import _seed as _seed_lists
from .test_overflow_sweep_browser import server  # noqa: F401
from .test_suggest_browser import Server
from .waits import open_page, redrawn, resize, sideways, sized

ALONE = """sel => [...document.querySelectorAll(sel)].filter(b => b.checkVisibility()).map(b => {
  let row = b.parentElement;
  while (row.getBoundingClientRect().width <= b.getBoundingClientRect().width + 2) {
    if (row === document.body) return '';
    row = row.parentElement;
  }
  const r = row.getBoundingClientRect(), q = b.getBoundingClientRect(), c = getComputedStyle(row);
  const mate = [...row.children].some(e => {
    const s = e.getBoundingClientRect();
    return !e.contains(b) && s.width && s.top < q.bottom - 2 && s.bottom > q.top + 2;
  });
  const start = q.left - r.left - parseFloat(c.paddingLeft), end = r.right - parseFloat(c.paddingRight) - q.right;
  return mate || start > 4 && (Math.abs(start - end) < 6 || end < 6) ? '' :
    `${b.textContent.trim()}: ${Math.round(start)} px before, ${Math.round(end)} px after`;
}).filter(Boolean)"""

LINES = """sel => {
  const r = document.createRange(), e = document.querySelector(sel); r.selectNodeContents(e);
  const tops = [];
  for (const b of r.getClientRects()) if (b.width && !tops.some(t => Math.abs(t - b.top) < b.height / 2)) tops.push(b.top);
  return tops.length;
}"""

SPLIT = """sel => [...document.querySelectorAll(sel)].filter(e => e.checkVisibility()).filter(e => {
  const mid = [...e.children].map(c => { const b = c.getBoundingClientRect(); return b.top + b.height / 2; });
  return Math.max(...mid) - Math.min(...mid) > e.firstElementChild.getBoundingClientRect().height / 2;
}).map(e => e.textContent.trim())"""


@pytest.mark.parametrize(
    "path, button",
    [
        ("/data-deleted", ".sio-p .ui-actions > .btn"),
        ("/account/details/archidekt", ".btn-outline-danger"),
        ("/forum/thread/700001", ".fm-links .btn"),
    ],
)
def test_a_button_alone_on_its_line_is_not_left_at_the_start(server: Server, path: str, button: str) -> None:  # noqa: F811
    _skip_without_chromium()
    with _browser(server) as open_at:
        for display in ("tablet", "laptop"):
            page = open_at(path, display, 1)
            assert page.locator(button).count(), path
            assert page.evaluate(ALONE, button) == [], (path, display)
            page.context.close()


def test_the_buttons_of_the_profile_card_stand_at_the_right_or_in_the_middle(server: Server) -> None:  # noqa: F811
    _skip_without_chromium()
    with _browser(server) as open_at:
        for display in ("tablet", "laptop"):
            page = open_at("/account/details/profile", display, 1)
            for name in ("Upload a picture…", "Open Archidekt"):
                before, after = page.locator("main .btn", has_text=name).first.evaluate("""b => {
                  const c = b.closest('.card, .panel, section'), s = getComputedStyle(c);
                  const r = c.getBoundingClientRect(), q = b.getBoundingClientRect();
                  return [q.left - r.left - parseFloat(s.paddingLeft), r.right - parseFloat(s.paddingRight) - q.right];
                }""")
                assert abs(before - after) < 6 or abs(after) < 6, (display, name, before, after)
            page.context.close()


def test_the_guide_side_list_shows_that_more_follows(server: Server) -> None:  # noqa: F811
    _skip_without_chromium()
    with _browser(server) as open_at:
        page = open_at("/guide/tut-start", "laptop", 1)
        side = page.locator(".gside")
        assert side.evaluate("e => e.scrollHeight > e.clientHeight + 40")
        assert side.evaluate("e => [e.matches('.more-start'), e.matches('.more-end')]") == [False, True]
        assert side.evaluate("e => getComputedStyle(e).maskImage") != "none"
        side.evaluate("e => e.scrollTo(0, e.scrollHeight)")
        redrawn(page)
        assert side.evaluate("e => [e.matches('.more-start'), e.matches('.more-end')]") == [True, False]


def test_the_rules_text_draws_its_mana_symbols_and_keeps_a_cost_whole(server: Server) -> None:  # noqa: F811
    _skip_without_chromium()
    with _browser(server) as open_at:
        for display in ("phone", "tablet"):
            page = open_at("/decks/42?view=brewer", display, 2)
            words = page.locator(".row.brew .tx")
            assert words.count()
            assert not [t for t in words.all_inner_texts() if "{" in t]
            assert page.locator(".row.brew .tx .pip").count()
            assert page.evaluate(SPLIT, ".row.brew .tx .pip-run") == []
            page.context.close()


@pytest.mark.parametrize("path", ["/lists/defaults", "/lists/tags", "/lists/btags"])
def test_the_line_under_a_list_title_has_at_most_two_lines(server: Server, path: str) -> None:  # noqa: F811
    _skip_without_chromium()
    with _browser(server) as open_at:
        _seed_lists(server.ark)
        page = open_at(path, "phone", 1)
        assert page.evaluate(LINES, ".ui-sub") <= 2
        assert page.locator(".lp-kept").count() == 2


def test_the_deck_name_field_shows_a_long_name_whole(server: Server) -> None:  # noqa: F811
    _skip_without_chromium()
    with _browser(server) as open_at:
        page = open_at("/decks/42/registration", "phone", 1)
        name = page.locator("#dx-pn")
        assert name.evaluate("e => e.offsetHeight") == page.locator("#dx-pg").evaluate("e => e.offsetHeight")
        page.evaluate(BROWSER_TEXT)
        redrawn(page)
        assert name.evaluate(
            "e => [e.scrollWidth <= e.clientWidth, e.scrollHeight <= e.clientHeight + 1]"
        ) == [
            True,
            True,
        ]


def test_the_export_text_fits_its_box_in_a_narrow_window(server: Server) -> None:  # noqa: F811
    _skip_without_chromium()
    with _browser(server) as open_at:
        page = open_at("/decks/42/export", "laptop", 2)
        resize(page, {"width": 940, "height": 800})
        body, text = page.evaluate("""() => {
          const t = [...document.querySelectorAll('.mtgbox .xpane textarea')].find(e => e.checkVisibility());
          return [t.closest('.body').clientHeight, t.offsetHeight];
        }""")
        assert 120 < text < body


def test_the_edhplay_button_is_at_the_bottom_right(server: Server) -> None:  # noqa: F811
    _skip_without_chromium()
    with _browser(server) as open_at:
        for display in ("laptop", "phone"):
            page = open_at("/decks/42", display, 1)
            page.evaluate("document.querySelector('[data-edhplay]').click()")
            box = page.get_by_role("dialog", name="Play on EDHPlay")
            box.locator(".acts .btn").wait_for()
            before, after = box.evaluate("""e => {
              const b = e.querySelector('.acts .btn').getBoundingClientRect(), r = e.querySelector('.acts').getBoundingClientRect();
              return [b.left - r.left, r.right - b.right];
            }""")
            assert abs(after) < 1, display
            assert before > 40 if display == "laptop" else before < 1, display
            page.context.close()


def test_the_first_card_shown_in_a_stack_stays_below_its_title(server: Server) -> None:  # noqa: F811
    _skip_without_chromium()
    with _browser(server) as open_at:
        page = open_at("/decks/42?view=stacks", "laptop", 1)
        gaps = page.evaluate("""() => [...document.querySelectorAll('.deckview.stacks .cards')].map(s => {
          const c = [...s.querySelectorAll(':scope > .c')];
          if (c.length < 3) return 0;
          c[0].style.display = 'none';
          return c[1].getBoundingClientRect().top - s.getBoundingClientRect().top;
        })""")
        assert len(gaps) and min(gaps) >= -1


def test_the_rows_of_backup_copies_and_games_fit_at_every_size(server: Server) -> None:  # noqa: F811
    _skip_without_chromium()
    long = "Backup of Aesi, Tyrant of Gyre Strait: Lands Matter Big Ramp Value Pile (Budget Upgrade, v3)"
    copies = history_view.backup_copies_html(
        [{"id": 901, "name": long, "backup_of": "42"}, {"id": 902, "name": "Backup"}],
        folder="MTG Assistant backups",
        names={"42": "Sample Commander Deck"},
    )
    games = report_page._games_html(
        {"game_list": [{"game": 12, "winner": 1, "turn": 11, "seconds": 754, "ended": "life"}] * 2},
        [{"deck": long}],
    ).replace("<details", "<details open")
    put = "([to, html]) => { document.querySelector(to).innerHTML = html; }"
    over = """() => [...document.querySelectorAll('.hy-copies .tr:not(.th), .rv-games .tr:not(.th)')].map(r => {
      const b = [...r.querySelectorAll(':scope > :not(.act), :scope .act > *')]
        .filter(e => e.checkVisibility()).map(e => e.getBoundingClientRect());
      return b.some((x, i) => b.slice(i + 1).some(y => x.left < y.right - 2 && y.left < x.right - 2
        && x.top < y.bottom - .5 && y.top < x.bottom - .5)) || b.some(x => x.right > r.getBoundingClientRect().right + 1);
    })"""
    with _browser(server) as open_at:
        for display, text in (("phone", 1), ("phone", 2), ("fold-600", 2), ("fold-720", 2), ("laptop", 1)):
            for path, to, html in (
                ("/history", ".wrap main, main", copies),
                ("/history/reports/r1", ".rv-page", games),
            ):
                page = open_at(path, display, 1)
                page.evaluate(put, [to, html])
                if text == 2:
                    page.evaluate(BROWSER_TEXT)
                redrawn(page)
                assert page.evaluate(over) == [False, False], (path, display, text)
                assert sideways(page) == 0, (path, display, text)
                page.context.close()


CHARTS = """() => [...document.querySelectorAll('.chart svg')].map(s => [s.querySelectorAll('text').length,
  [...s.querySelectorAll('text[display=none]')].map(t => t.textContent)])"""


TOUCHING = """() => [...document.querySelectorAll('.chart svg')].flatMap(s => {
  const t = [...s.querySelectorAll('text')].map(e => [e.textContent, e.getBoundingClientRect()]);
  return t.flatMap(([a, x], i) => t.slice(i + 1).filter(([, y]) => x.left < y.right - 1 && y.left < x.right - 1
    && x.top < y.bottom - 1 && y.top < x.bottom - 1).map(([b]) => a + ' on ' + b));
})"""


@pytest.mark.parametrize("display", ["phone", "app", "fold-600", "laptop"])
def test_no_chart_label_is_left_out_and_a_wide_chart_scrolls(server: Server, display: str) -> None:  # noqa: F811
    _skip_without_chromium()
    with _browser(server) as open_at:
        for text in (1, 2):
            page = open_at("/history/reports/r1", display, text)
            charts = page.evaluate(CHARTS)
            assert len(charts) == 4 and all(n > 8 for n, _hidden in charts)
            assert [hidden for _n, hidden in charts if hidden] == [], text
            assert page.evaluate(TOUCHING) == [], text
            assert sideways(page) == 0
            wide = page.locator(".chart-scroll").first
            room = wide.evaluate("e => e.scrollWidth - e.clientWidth")
            assert (room > 1) == wide.evaluate("e => e.matches('.more-end')")
            assert (room > 1) == (wide.get_attribute("tabindex") == "0")
            if display == "phone":
                assert room > 1
                wide.focus()
                assert wide.evaluate("e => getComputedStyle(e).outlineOffset") == "-2px"
                wide.evaluate("e => e.scrollTo(e.scrollWidth, 0)")
                redrawn(page)
                assert wide.evaluate("e => [e.matches('.more-start'), e.matches('.more-end')]") == [
                    True,
                    False,
                ]
            page.context.close()


def test_the_price_chart_keeps_every_day_on_a_phone(server: Server) -> None:  # noqa: F811
    _skip_without_chromium()
    with _browser(server) as open_at:
        for text in (1, 2):
            page = open_at("/watchlist", "phone", text)
            page.locator("[aria-label*='chart and alert']").first.click()
            page.locator(".pc").first.wait_for()
            days = page.locator(".pc").first.locator(".pc-x span")
            assert days.count() >= 3
            assert all(d.is_visible() for d in days.all())
            assert sideways(page) == 0
            page.context.close()


def test_an_empty_side_of_a_comparison_says_so_in_words(server: Server) -> None:  # noqa: F811
    _skip_without_chromium()
    with _browser(server) as open_at:
        page = open_at("/decks/42/compare?with=50", "laptop", 1)
        side = page.locator(".cmp-none").first
        assert side.inner_text().split("\n")[-1] == "Nothing is only in “Long categories”."
        assert not page.get_by_text("None", exact=True).count()
        tops = page.locator(".cmp-cols > section").evaluate_all(
            "s => s.map(e => e.getBoundingClientRect().top)"
        )
        assert len(set(tops)) == 1 and side.bounding_box()["y"] < tops[0]


def test_the_exported_report_shows_each_chart_whole(server: Server, tmp_path) -> None:  # noqa: F811
    _skip_without_chromium()
    faults = """() => [...document.querySelectorAll('.chart-scroll')].flatMap(e => {
      const b = e.getBoundingClientRect(), from = b.left - e.scrollLeft, end = from + e.scrollWidth;
      const t = [...e.querySelectorAll('text')].map(x => [x.textContent, x.getBoundingClientRect()]);
      if (e.scrollWidth > e.clientWidth + 1 && !['auto', 'scroll'].includes(getComputedStyle(e).overflowX)) return ['stuck'];
      if (e.tabIndex !== 0 || b.left < 0 || b.right > innerWidth) return ['no key or no room'];
      return t.filter(([, r]) => r.left < from - .5 || r.right > end + .5 || r.bottom > b.bottom + 1 || r.top < b.top - 1)
        .map(([w]) => w + ' is cut').concat(t.flatMap(([w, r], i) => t.slice(i + 1).filter(([, q]) =>
          r.left < q.right - .5 && q.left < r.right - .5 && r.top < q.bottom - .5 && q.top < r.bottom - .5)
          .map(([v]) => w + ' on ' + v)));
    })"""
    saved = tmp_path / "report.html"
    with _browser(server) as open_at:
        for display in ("phone", "fold-600", "laptop"):
            page = open_at("/history/reports/r1", display, 1)
            saved.write_bytes(page.request.get(f"{server.base}/history/reports/r1/export.html").body())
            open_page(page, saved.as_uri())
            for size in (1, 2):
                if size == 2:
                    page.evaluate(
                        sized("document.documentElement.style.setProperty('font-size', '28px', 'important')")
                    )
                wide = page.locator(".chart-scroll").evaluate_all(
                    "c => c.map(e => e.scrollWidth - e.clientWidth)"
                )
                assert len(wide) == 4 and (size == 2 or max(wide) <= 1), (display, wide)
                assert page.evaluate(faults) == [], (display, size)
                assert sideways(page) <= 0, (display, size)
            page.context.close()


def test_a_wide_button_of_the_filters_fills_its_line_at_large_text_only(server: Server) -> None:  # noqa: F811
    _skip_without_chromium()
    share = "b => b.getBoundingClientRect().width / b.closest('.rbar').getBoundingClientRect().width"
    alone = """b => ![...b.parentElement.children].some(e => e !== b && e.checkVisibility() && e.offsetWidth
      && e.getBoundingClientRect().top < b.getBoundingClientRect().bottom - 2
      && e.getBoundingClientRect().bottom > b.getBoundingClientRect().top + 2)"""
    with _browser(server) as open_at:
        clear = open_at("/decks?q=a", "fold-600", 1).locator(".rbar .clr")
        assert clear.evaluate(share) < 0.5
        seen = 0
        for path in ("/search?q=alice", "/decks?q=a", "/precons?q=a"):
            for display in ("fold-600", "fold-673", "fold-800", "tablet"):
                page = open_at(path, display, 2)
                clear = page.locator(".rbar .clr")
                if clear.evaluate(alone):
                    seen += 1
                    assert clear.evaluate(share) > 0.9, (path, display)
                page.context.close()
        assert seen


def test_the_guide_tables_keep_a_readable_column(server: Server) -> None:  # noqa: F811
    _skip_without_chromium()
    with _browser(server) as open_at:
        page = open_at("/guide/ref-approval", "tablet", 1)
        widths = page.locator(".guide table td").evaluate_all(
            "c => c.filter(e => e.checkVisibility()).map(e => e.offsetWidth)"
        )
        assert widths and min(widths) >= 120


def test_a_status_label_and_a_tag_stay_whole(server: Server) -> None:  # noqa: F811
    _skip_without_chromium()
    with _browser(server) as open_at:
        _seed_lists(server.ark)
        page = open_at("/account/details/archidekt", "phone", 2)
        name, label = page.locator("p .as-one > *").evaluate_all(
            "s => s.map(e => { const r = e.getBoundingClientRect(); return [r.top, r.bottom]; })"
        )
        assert name[0] < label[1] and label[0] < name[1]
        page = open_at("/lists/btags", "laptop", 2)
        dot, words = page.locator(".lp-tagc").first.evaluate(
            "e => [...e.children].slice(0, 2).map(c => { const r = c.getBoundingClientRect(); return [r.top, r.bottom]; })"
        )
        assert dot[0] < words[1] and words[0] < dot[1]


def test_the_binder_list_says_each_fact_once_on_a_phone(server: Server) -> None:  # noqa: F811
    _skip_without_chromium()
    with _browser(server) as open_at:
        for text in (1, 2):
            page = open_at("/collection?view=list", "phone", text)
            row = page.locator(".colllist .tr:not(.th)").first.inner_text()
            assert row.count("Near Mint") == 1 and row.upper().count("COPIES") == 1
            page.context.close()
        for display, text in (("fold-720", 1), ("tablet", 1), ("tablet", 2), ("phone", 1)):
            page = open_at("/forum/Archidekt/General", display, text)
            assert page.locator(".fm .tr:not(.th)").first.inner_text().count(" ago") == 1, (display, text)
            page.context.close()


def test_the_brewer_view_keeps_its_prices_at_large_text(server: Server) -> None:  # noqa: F811
    _skip_without_chromium()
    shown = "p => p.filter(e => e.checkVisibility() && e.textContent.trim()).length"
    with _browser(server) as open_at:
        for display in ("fold-884", "laptop"):
            page = open_at("/decks/42?view=brewer", display, 1)
            prices = page.locator(".row.brew .price")
            before = prices.evaluate_all(shown)
            page.evaluate(BROWSER_TEXT)
            redrawn(page)
            assert before and prices.evaluate_all(shown) == before


def test_remove_keeps_its_word_in_the_selection_bar(server: Server) -> None:  # noqa: F811
    _skip_without_chromium()
    with _browser(server) as open_at:
        for display in ("fold-600", "fold-884"):
            page = open_at("/collection", display, 2)
            page.locator(".col-select").click()
            assert page.locator(".ui-bar .btn-outline-danger .lbl").is_visible(), display
            page.context.close()


@pytest.mark.parametrize(
    "path, bar",
    [
        ("/collection?add=1", ".coltabs"),
        ("/decks/new", ".nd-tabs"),
        ("/decks/42/export", ".xtabs"),
        ("/lists/custom?new=1", ".lp-faces"),
        ("/decks", ".mtgbox .segc:not(.hubseg)"),
    ],
)
def test_an_arrow_key_moves_to_the_next_tab_and_stays_on_it(server: Server, path: str, bar: str) -> None:  # noqa: F811
    _skip_without_chromium()
    with _browser(server) as open_at:
        _seed_lists(server.ark)
        page = open_at(path, "laptop")
        if path == "/decks":
            page.locator(".deck .kebab").first.click()
            page.locator("[role=menuitem]:visible", has_text="Export").first.click()
        page.locator(f"{bar} [role=tab]:visible").first.wait_for()
        if bar == ".lp-faces":
            page.evaluate("document.querySelector('#cc-back').click()")
        tabs = page.locator(f"{bar} [role=tab]:enabled")
        words = [t.strip() for t in tabs.all_inner_texts()]
        assert len(words) > 1
        tabs.first.click()
        tabs.first.focus()
        for key, want in (("ArrowRight", 1), ("ArrowLeft", 0), ("ArrowLeft", -1), ("ArrowRight", 0)):
            page.keyboard.press(key)
            assert (
                page.evaluate(
                    """bar => [document.activeElement, document.querySelector(bar + ' [aria-selected=true]')]
                  .map(e => e.textContent.trim())""",
                    bar,
                )
                == [words[want]] * 2
            ), (key, words)


def test_the_instructions_to_copy_use_the_whole_card_at_large_text(server: Server) -> None:  # noqa: F811
    _skip_without_chromium()
    with _browser(server) as open_at:
        for path, display in (("/skill", "phone"), ("/skill", "app"), ("/install?for=chatgpt", "phone")):
            page = open_at(path, display, 1)
            share = """() => [...document.querySelectorAll('.setup .copyfield')].map(e => {
              const c = e.closest('.card'), s = getComputedStyle(c);
              return e.offsetWidth / (c.clientWidth - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight));
            })"""
            assert max(page.evaluate(share)) < 0.97
            page.evaluate(BROWSER_TEXT)
            redrawn(page)
            assert min(page.evaluate(share)) > 0.99, display
            page.context.close()


def test_the_table_view_shows_the_same_columns_at_both_text_sizes(server: Server) -> None:  # noqa: F811
    _skip_without_chromium()
    shown = """() => ['ty', 'set', 'price', 'mv', 'mc'].filter(c =>
      [...document.querySelectorAll('.deckview.table .row .' + c)].some(e => e.checkVisibility()))"""
    with _browser(server) as open_at:
        for width in (768, 772, 775, 776):
            page = open_at("/decks/42?view=table", "tablet", 1)
            resize(page, {"width": width, "height": 900})
            usual = page.evaluate(shown)
            page.evaluate(BROWSER_TEXT)
            redrawn(page)
            assert usual == page.evaluate(shown) == ["ty", "set", "price", "mv", "mc"], width
            page.context.close()


@pytest.mark.parametrize("display", ["phone", "fold-600", "tablet", "laptop"])
def test_the_table_view_headings_fit_their_columns(server: Server, display: str) -> None:  # noqa: F811
    _skip_without_chromium()
    wide = """() => [...document.querySelectorAll('.deckview.table .th > *')].filter(e => e.checkVisibility())
      .filter(e => {
        const r = document.createRange(); r.selectNodeContents(e);
        return r.getBoundingClientRect().width > e.getBoundingClientRect().width + .5;
      }).map(e => e.textContent.trim())"""
    with _browser(server) as open_at:
        page = open_at("/decks/42?view=table", display, 1)
        if display == "tablet":
            resize(page, {"width": 772, "height": 900})
        assert page.locator(".deckview.table .th:visible").count()
        assert page.evaluate(wide) == []
        page.evaluate(BROWSER_TEXT)
        redrawn(page)
        assert page.evaluate(wide) == []


def test_home_without_scripts_fits_a_phone_at_large_text(server: Server) -> None:  # noqa: F811
    _skip_without_chromium()
    labels = """() => {
      const b = [...document.querySelectorAll('.tabbar .lbl')].filter(e => e.checkVisibility())
        .map(e => e.getBoundingClientRect()).sort((x, y) => x.left - y.left);
      return b.length > 3 && b.every((x, i) => !i || x.left >= b[i - 1].right - .5);
    }"""
    with _browser(server) as open_at:
        for display in ("phone", "app"):
            page = open_at("/", display, 1, scripts=False)
            page.evaluate(
                sized("document.documentElement.style.setProperty('font-size', '28px', 'important')")
            )
            assert sideways(page) == 0 and page.evaluate(labels), display
            page.evaluate("document.documentElement.style.removeProperty('font-size')")
            page.evaluate(M.TEXT_SCALE, 2)
            assert sideways(page) == 0, display
            page.context.close()


@pytest.mark.parametrize("path, cell", [("/forum", ".fm-n"), ("/collection?view=list", ".qc")])
def test_a_number_has_its_name_where_the_heading_row_is_hidden(server: Server, path: str, cell: str) -> None:  # noqa: F811
    _skip_without_chromium()
    nameless = """sel => [...document.querySelectorAll('.ui-table')].filter(t => t.querySelector('.tr:not(.th) ' + sel))
      .filter(t => t.querySelector('.th').checkVisibility() === t.querySelector('.tr:not(.th) ' + sel + ' > .cl').checkVisibility())
      .length"""
    with _browser(server) as open_at:
        for display in ("phone", "fold-600", "laptop"):
            page = open_at(path, display, 1)
            assert page.locator(f"{cell}:visible").count()
            assert page.evaluate(nameless, cell) == 0, display
            page.context.close()


@pytest.mark.parametrize("path", ["/account", "/collection/lists", "/binder"])
def test_the_parts_of_a_settings_row_stay_whole_and_apart_on_a_narrow_phone(
    server: Server,  # noqa: F811
    path: str,
) -> None:
    _skip_without_chromium()
    faults = """() => [...document.querySelectorAll('.ygrp .rows > .yrow:not(details), .ygrp details.yrow > summary')].filter(r => r.checkVisibility()).flatMap(r => {
      const box = e => { const g = document.createRange(); g.selectNodeContents(e); return [...g.getClientRects()]; };
      const icon = r.querySelector(':scope > svg.i'), parts = [...r.querySelectorAll(':scope > :is(.lbl,.val)')];
      const lines = parts.map(box), out = [];
      const meet = (a, b) => a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1;
      if (icon && lines.flat().some(l => meet(l, icon.getBoundingClientRect()))) out.push('icon: ' + r.textContent);
      if (lines.length > 1 && lines[0].some(a => lines[1].some(b => meet(a, b)))) out.push('value: ' + r.textContent);
      const name = r.querySelector(':scope > .lbl');
      if (name && !name.children.length) for (const m of name.textContent.matchAll(/\\S+/g)) {
        const g = document.createRange(); g.setStart(name.firstChild, m.index); g.setEnd(name.firstChild, m.index + m[0].length);
        if (g.getClientRects().length > 1 && !/-/.test(m[0])) out.push('split: ' + m[0]);
      }
      return out;
    })"""
    with _browser(server) as open_at:
        page = open_at(path, "phone", 1)
        resize(page, {"width": 320, "height": 640})
        page.evaluate(BROWSER_TEXT)
        redrawn(page)
        assert page.locator(".ygrp .rows > .yrow:visible").count()
        assert page.evaluate(faults) == []
