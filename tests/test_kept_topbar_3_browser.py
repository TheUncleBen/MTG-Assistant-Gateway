from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import pytest

from .test_kept_topbar_suggest_browser import chromium, made_page, server
from .test_suggest_browser import Server
from .waits import frame

pytest.importorskip("playwright")

__all__ = ["chromium", "server"]

PIECES = {
    "cnt": "<span class='cnt' style='width:{}px;flex-shrink:0;height:30px'>Count</span>",
    "sel": "<button type='button' class='btn' style='width:{}px;flex:none'>Select</button>",
    "sort": "<span class='g sort' style='width:{}px;min-width:{}px'><span>Sort</span></span>",
    "view": "<span class='segc view'><i style='display:block;width:{}px;height:30px'></i></span>",
    "size": "<span class='g size cardsize' style='width:{}px;height:30px'></span>",
}
SIZES = {"cnt": 150, "sel": 90, "sort": 300, "view": 110, "size": 130}
LINES = """() => {
  const bar = document.querySelector('.rbar');
  const kids = [...bar.children].filter(k => !k.matches('.brk, .brka'))
    .map(k => [k.getBoundingClientRect(), k.className.split(' ').pop()])
    .sort((a, b) => a[0].top - b[0].top);
  const lines = [];
  for (const [r, name] of kids) {
    const line = lines.find(l => r.top < l.bottom - 1);
    if (line) line.names.push(name); else lines.push({bottom: r.bottom, names: [name]});
  }
  return lines.map(l => l.names.sort());
}"""


def results_bar() -> str:
    made = {k: PIECES[k].format(v, v) for k, v in SIZES.items()}
    return (
        "<div class='spanel' style='padding:0;width:900px'><div class='rbar'>"
        f"{made['cnt']}{made['sel']}<span class='brka'></span>{made['sort']}<span class='brk'></span>"
        f"{made['view']}{made['size']}</div></div>"
    )


def test_at_its_narrowest_the_count_keeps_select_and_the_two_switches_stay_together(
    chromium, server: Server
) -> None:
    with made_page(chromium, server, results_bar()) as page:
        page.evaluate(
            "() => { document.querySelector('.spanel').style.width = '390px';"
            " window.dispatchEvent(new Event('resize')); }"
        )
        frame(page)
        frame(page)
        lines = page.evaluate(LINES)
        assert lines[0] == ["btn", "cnt"] and ["cardsize", "view"] in lines, lines


def row(label: str, value: str = "", *, style: str = "") -> str:
    val = f"<span class='val'>{value}</span>" if value else ""
    return f"<div class='yrow'><span class='lbl' style='{style}'>{label}</span>{val}</div>"


@contextmanager
def settings(chromium, server: Server, *rows: str) -> Iterator[list[bool]]:
    body = f"<section class='ygrp' style='width:300px'><div class='rows'>{''.join(rows)}</div></section>"
    with made_page(chromium, server, body, width=360, phone=True) as page:
        frame(page)
        yield page.evaluate(
            "() => [...document.querySelectorAll('.yrow')].map(r => { const v = r.querySelector('.val');"
            " return !!v && v.getBoundingClientRect().left >="
            " r.querySelector('.lbl').getBoundingClientRect().right - 1; })"
        )


LONG = "Every card in the whole collection, newest printing first"
SHORT = row("Theme", "Dark")
NOWRAP = "white-space:nowrap"


@pytest.mark.parametrize(
    ("rows", "trails"),
    [
        pytest.param([SHORT, row("Cards", "All")], [True, True], id="all-fit-so-all-trail"),
        pytest.param([SHORT, row("Sorted by", LONG)], [False, False], id="one-does-not-so-all-stack"),
        pytest.param(
            [row("Sorted by", LONG), row("Watched", "1,204")], [False, True], id="a-count-trails-anyway"
        ),
        pytest.param(
            [SHORT, row("A deck with no value and a name long enough to take a second line")],
            [True, False],
            id="a-row-without-a-value-has-no-say",
        ),
        pytest.param(
            [SHORT, row("Binder<small style='display:block'>Shared with friends</small>", "Open")],
            [True, True],
            id="a-sub-line-under-the-label-is-not-a-wrap",
        ),
        pytest.param(
            [
                SHORT,
                row("The Extraordinarily Long Winded Deck Name Of Doom", "Old", style=NOWRAP),
            ],
            [False, False],
            id="a-label-that-runs-past-the-row-stacks",
        ),
    ],
)
def test_settings_values_sit_beside_their_labels_only_when_every_row_can(
    chromium, server: Server, rows: list[str], trails: list[bool]
) -> None:
    with settings(chromium, server, *rows) as got:
        assert got == trails
