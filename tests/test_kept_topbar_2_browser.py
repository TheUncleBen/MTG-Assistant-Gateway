from __future__ import annotations

import pytest

from mtg_gateway.theme import hub_switch

from .test_kept_topbar_suggest_browser import chromium, made_page, server
from .test_suggest_browser import Server
from .waits import frame, poll

pytest.importorskip("playwright")

__all__ = ["chromium", "server"]

PLACES = [
    "Waiting changes",
    "History of changes",
    "Connected apps here",
    "Reports and more",
    "Approval settings",
]
VIEWS = ["Category", "Type of card", "Mana value", "Colour identity"]


def places(current: int) -> str:
    return hub_switch("Parts", [(f"/p{i}", t, str(i)) for i, t in enumerate(PLACES)], str(current))


def segmented(*labels: str, ident: str = "s") -> str:
    buttons = "".join(f"<button type='button'>{t}</button>" for t in labels)
    return f"<div class='ui-seg' id='{ident}'>{buttons}</div>"


def chips(ident: str) -> str:
    return f"<nav class='ui-chips' id='{ident}'>" + "".join(f"<a href='#'>{t}</a>" for t in VIEWS) + "</nav>"


def boxed(inner: str, width: int) -> str:
    return f"<div id='box' style='width:{width}px'>{inner}</div>"


def set_width(page, width: float) -> None:
    page.evaluate("w => { document.getElementById('box').style.width = w + 'px'; }", width)
    for _ in range(3):
        frame(page)


def stacked(page, sel: str = "#s") -> bool:
    tops = page.evaluate("s => [...document.querySelector(s).children].map(k => k.offsetTop)", sel)
    return len(set(tops)) > 1


def widths(page, sel: str) -> list[float]:
    return page.evaluate(
        "s => [...document.querySelector(s).children].map(k => k.getBoundingClientRect().width)", sel
    )


@pytest.mark.parametrize("width", [300, 500])
def test_a_place_switch_opens_scrolled_to_the_pages_own_part(chromium, server: Server, width: int) -> None:
    with made_page(chromium, server, boxed(places(3), width)) as page:
        inside = page.evaluate(
            "() => { const n = document.querySelector('.hubseg').getBoundingClientRect(),"
            " c = document.querySelector('[aria-current=page]').getBoundingClientRect();"
            " return c.left >= n.left - 1 && c.right <= n.right + 1; }"
        )
        assert inside


def test_a_compact_switch_wider_than_its_line_never_hides_a_part_without_saying_so(
    chromium, server: Server
) -> None:
    with made_page(chromium, server, boxed(segmented(*VIEWS), 180)) as page:
        hidden = page.evaluate(
            "() => { const n = document.getElementById('s'), r = n.getBoundingClientRect();"
            " return [...n.children].filter(k => k.getBoundingClientRect().right > r.right + 1).length"
            " && !n.classList.contains('more-end'); }"
        )
        assert not hidden


def test_a_row_with_a_single_pixel_out_of_sight_already_shows_the_fade(chromium, server: Server) -> None:
    one_line = "#c > a{flex:none;white-space:nowrap}"
    with made_page(chromium, server, boxed(chips("c"), 900), style=one_line) as page:
        full = page.evaluate(
            "() => { const n = document.getElementById('c'); n.style.width = 'max-content';"
            " return n.scrollWidth; }"
        )
        mask = "() => getComputedStyle(document.getElementById('c')).maskImage"
        for short, faded in ((0, False), (1, True)):
            page.evaluate(
                "w => { document.getElementById('c').style.width = w + 'px';"
                " window.dispatchEvent(new Event('resize')); }",
                full - short,
            )
            over = page.evaluate(
                "() => { const n = document.getElementById('c'); return n.scrollWidth - n.clientWidth; }"
            )
            assert over == short
            assert (page.evaluate(mask) != "none") is faded, short


def test_parts_are_equal_only_where_the_line_has_room_for_that_even_after_it_widens(
    chromium, server: Server
) -> None:
    switch = hub_switch("Parts", [("/a", "All", "a"), ("/b", "Decks I watch closely", "b")], "a")
    with made_page(chromium, server, boxed(switch, 900)) as page:
        widest = widths(page, ".hubseg")
        assert abs(widest[0] - widest[1]) <= 1, widest
        set_width(page, 2 * widest[0] - 30)
        narrow = widths(page, ".hubseg")
        inside = page.evaluate(
            "() => { const n = document.querySelector('.hubseg'); return n.scrollWidth <= n.clientWidth; }"
        )
        assert inside and narrow[0] < narrow[1] - 20, narrow
        set_width(page, 900)
        wide = widths(page, ".hubseg")
        assert abs(wide[0] - wide[1]) <= 1, wide


def test_only_boxed_tabs_stack_and_a_place_switch_keeps_to_one_scrolling_row(
    chromium, server: Server
) -> None:
    tabs = "".join(f"<button type='button' role='tab'>{t}</button>" for t in VIEWS)
    body = boxed(places(0) + f"<div class='hubseg segc' role='tablist' id='t'>{tabs}</div>", 200)
    with made_page(chromium, server, body, width=360, phone=True) as page:
        assert stacked(page, "#t")
        assert not stacked(page, "nav.hubseg")
        assert page.evaluate(
            "() => { const n = document.querySelector('nav.hubseg'); return n.scrollWidth > n.clientWidth; }"
        )


def test_a_stretched_switch_unstacks_once_its_parts_fit_side_by_side_again(chromium, server: Server) -> None:
    body = boxed(segmented("Bar", "Pie"), 360)
    style = "#box .ui-seg{display:flex;width:100%}"
    with made_page(chromium, server, body, style=style, width=420, phone=True) as page:
        assert not stacked(page)
        set_width(page, 70)
        assert stacked(page)
        set_width(page, 360)
        assert not stacked(page)


def test_a_switch_at_the_edge_does_not_flip_between_stacked_and_side_by_side(
    chromium, server: Server
) -> None:
    with made_page(chromium, server, boxed(segmented(*VIEWS), 900)) as page:
        need = page.evaluate("() => document.getElementById('s').scrollWidth")
        set_width(page, need + 4)
        assert not stacked(page)
        set_width(page, need - 40)
        assert stacked(page)
        set_width(page, need + 4)
        assert stacked(page)
        set_width(page, need + 30)
        assert not stacked(page)


def test_a_switch_is_laid_out_again_when_its_parts_text_grows_later(chromium, server: Server) -> None:
    body = boxed(segmented("Bar", "Pie"), 300)
    style = "#box #s{display:flex;width:300px!important;height:60px}"
    with made_page(chromium, server, body, style=style, width=420, phone=True) as page:
        assert not stacked(page)
        page.add_style_tag(content="#s > button{font-size:90px}")
        poll(page, lambda: stacked(page))


def test_laying_a_switch_out_again_never_loops_the_resize_observer(chromium, server: Server) -> None:
    with made_page(chromium, server, boxed(segmented(*VIEWS), 900)) as page:
        page.evaluate(
            "() => { window.loops = []; addEventListener('error', e => window.loops.push(e.message)); }"
        )
        set_width(page, 150)
        assert stacked(page)
        set_width(page, 900)
        assert not stacked(page)
        assert page.evaluate("() => window.loops") == []


def test_a_switch_a_script_draws_later_gets_the_same_faded_edge(chromium, server: Server) -> None:
    with made_page(chromium, server, boxed("", 150)) as page:
        page.evaluate("h => { document.getElementById('box').innerHTML = h; }", chips("late"))
        poll(
            page,
            lambda: (
                page.evaluate("() => getComputedStyle(document.getElementById('late')).maskImage") != "none"
            ),
        )
