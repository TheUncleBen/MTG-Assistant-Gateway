# ruff: noqa: E501
from __future__ import annotations

import pytest

from .test_fix_round_pages_browser import BROWSER_TEXT, _browser, _skip_without_chromium
from .test_lists_page import _seed as _seed_lists
from .test_overflow_sweep_browser import server  # noqa: F401
from .test_suggest_browser import Server
from .waits import redrawn, sideways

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
        ("/account/details/profile", ".pr-me .ui-actions .btn, .ui-actions.center .btn"),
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
        page.set_viewport_size({"width": 940, "height": 800})
        redrawn(page)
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


def test_backup_copies_show_one_button_shape_at_each_size(server: Server) -> None:  # noqa: F811
    _skip_without_chromium()
    with _browser(server) as open_at:
        for display, text in (("phone", 1), ("phone", 2), ("laptop", 1)):
            page = open_at("/history?tab=copies", display, text)
            over = page.evaluate("""() => [...document.querySelectorAll('.hy-copies .tr:not(.th)')].filter(r => {
              const b = [...r.children].filter(e => e.checkVisibility()).map(e => e.getBoundingClientRect());
              return b.some((x, i) => b.slice(i + 1).some(y => x.left < y.right - 2 && y.left < x.right - 2 && x.top < y.bottom - 2 && y.top < x.bottom - 2));
            }).length""")
            assert over == 0, (display, text)
            page.context.close()


CHARTS = """() => [...document.querySelectorAll('.chart svg')].map(s => [s.querySelectorAll('text').length,
  [...s.querySelectorAll('text[display=none]')].map(t => t.textContent)])"""


@pytest.mark.parametrize("display", ["phone", "app", "fold-600", "laptop"])
def test_no_chart_label_is_left_out_and_a_wide_chart_scrolls(server: Server, display: str) -> None:  # noqa: F811
    _skip_without_chromium()
    with _browser(server) as open_at:
        for text in (1, 2):
            page = open_at("/history/reports/r1", display, text)
            charts = page.evaluate(CHARTS)
            assert len(charts) == 4 and all(n > 8 for n, _hidden in charts)
            assert [hidden for _n, hidden in charts if hidden] == [], text
            assert sideways(page) == 0
            wide = page.locator(".chart-scroll").first
            room = wide.evaluate("e => e.scrollWidth - e.clientWidth")
            assert (room > 1) == wide.evaluate("e => e.matches('.more-end')")
            if display == "phone":
                assert room > 1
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
