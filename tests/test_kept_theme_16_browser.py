from __future__ import annotations

from pathlib import Path

import pytest

from mtg_gateway import theme, ui

from .test_kept_theme_15_browser import bar, box, one_line, panel, shown, under
from .test_kept_topbar_suggest_browser import chromium, made_page, rows_of, server
from .test_suggest_browser import Server
from .waits import redrawn

pytest.importorskip("playwright")

__all__ = ["chromium", "server"]


@pytest.mark.parametrize("width", [640, 1360])
def test_the_bar_reads_count_then_switches_then_sort_then_clear_at_every_width(
    chromium, server: Server, width: int
) -> None:
    with shown(chromium, server, panel(bar(), width=width), width=1400) as page:
        parts = [box(page, f".rbar {s}") for s in (".view", ".g.cardsize", ".g.sort", ".clr")]
        spots = [(p["t"] + p["h"] / 2, p["l"]) for p in parts]
        rows = [(round(y / 20), x) for y, x in spots]
        assert rows == sorted(rows), rows


def test_in_two_rows_the_count_stands_beside_the_switches_and_sort_fills_its_own_row(
    chromium, server: Server
) -> None:
    with shown(chromium, server, panel(bar(clear=False), width=640), width=1000) as page:
        rbar = box(page, ".rbar")
        view = box(page, ".rbar .view")
        size = box(page, ".rbar .g.cardsize")
        sort = box(page, ".rbar .g.sort")
        count = box(page, ".rbar .cnt")
        assert one_line(count, view) and one_line(view, size) and under(sort, view)
        assert abs(count["l"] - rbar["l"]) <= 1 and abs(size["r"] - rbar["r"]) <= 1, (rbar, count, size)
        assert abs(sort["l"] - rbar["l"]) <= 1 and abs(sort["r"] - rbar["r"]) <= 1, (rbar, sort)


def test_in_the_tallest_layout_the_switches_still_come_before_sort(chromium, server: Server) -> None:
    with shown(chromium, server, panel(bar(select=True), width=300), width=1000) as page:
        assert page.locator(".rbar.rb-six").count() == 1
        assert under(box(page, ".rbar .g.sort"), box(page, ".rbar .view"))


def test_switches_alone_on_a_line_keep_their_own_widths(chromium, server: Server) -> None:
    widths: list[list[float]] = []
    for width in (420, 850):
        with shown(chromium, server, panel(bar(), width=width), width=1000) as page:
            widths.append([box(page, f".rbar {s}")["w"] for s in (".view", ".g.cardsize")])
    assert widths[0] == pytest.approx(widths[1], abs=1)


def test_the_loading_bar_creeps_towards_the_end_and_never_finishes_on_its_own(
    chromium, server: Server
) -> None:
    with made_page(
        chromium, server, "<div class='navprogress'></div>", width=1000, motion="no-preference"
    ) as page:
        page.evaluate("() => document.documentElement.classList.add('navigating')")
        width = page.evaluate(
            "() => { const bar = document.querySelector('.navprogress');"
            " bar.getAnimations().forEach(a => a.finish()); return bar.getBoundingClientRect().width; }"
        )
        assert 800 < width < 990, width


def test_at_200_percent_on_a_narrow_phone_a_long_heading_word_stays_whole(chromium, server: Server) -> None:
    body = "<main class='wrap'><h1>Preconstructed</h1></main>"
    with made_page(chromium, server, body, style="html{font-size:28px}", width=320, phone=True) as page:
        assert rows_of(page, "h1", "Preconstructed") == 1
        right = page.evaluate(
            "() => { const h = document.querySelector('h1');"
            " return h.getBoundingClientRect().left + h.scrollWidth; }"
        )
        assert right <= 320, right


BOX_JS = "<script src='/static/box.js' defer></script>"
NAME_TITLE = """() => {
  const title = document.querySelector('.mtgbox .bh h2'), span = document.createElement('span');
  const size = parseFloat(getComputedStyle(title).fontSize);
  span.style.whiteSpace = 'nowrap';
  title.appendChild(span);
  let word = 'Mammoth';
  for (let i = 0; (span.textContent = word, span.getBoundingClientRect().width < 10.8 * size); i++)
    word += 'wardening'[i % 9];
  title.textContent = 'Price alert: ' + word;
  return word;
}"""


def test_a_box_title_with_a_word_longer_than_its_line_keeps_the_size_of_the_text(
    chromium, server: Server
) -> None:
    body = ui.box("alert", "Price alert", "<p>Alert settings</p>", open=True)
    style = "html{font-size:28px}"
    with made_page(chromium, server, body, scripts=BOX_JS, style=style, width=320, phone=True) as page:
        page.wait_for_selector(".mtgbox-scrim.in")
        word = page.evaluate(NAME_TITLE)
        redrawn(page)
        drawn = page.eval_on_selector(
            ".mtgbox .bh h2",
            "e => parseFloat(getComputedStyle(e).fontSize) * (parseFloat(e.style.zoom) || 1)",
        )
        assert rows_of(page, ".mtgbox .bh h2", word) == 1 or drawn == pytest.approx(28, abs=0.5), (
            word,
            drawn,
        )


def test_each_static_file_is_read_once_however_many_pages_name_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    read: list[str] = []
    real = Path.read_bytes

    def counted(path: Path) -> bytes:
        read.append(path.name)
        return real(path)

    monkeypatch.setattr(Path, "read_bytes", counted)
    doc = "<script src='/static/topbar.js'></script><script src='/static/select.js'></script>"
    first = theme.versioned_static(doc)
    after_one = len(read)
    assert "?v=" in first
    for _ in range(5):
        assert theme.versioned_static(doc) == first
    assert len(read) == after_one, read
