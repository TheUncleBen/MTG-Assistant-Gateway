from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import pytest

from mtg_gateway import searchpanel as sp

from .test_kept_topbar_suggest_browser import PAGE, chromium, made_page, server
from .test_suggest_browser import Server
from .waits import frame, open_page

pytest.importorskip("playwright")

__all__ = ["chromium", "server"]

ORDERS = (("updated", "Updated, newest first"), ("name", "Name"))
SELECT = "<button type='button' class='btn'>Select</button>"
BOXES = """(sel) => [...document.querySelectorAll(sel)].map(e => {
  const b = e.getBoundingClientRect();
  return {l: b.left, t: b.top, r: b.right, b: b.bottom, w: b.width, h: b.height};
})"""


def box(page, selector: str) -> dict[str, float]:
    got = page.evaluate(BOXES, selector)
    assert got, selector
    return got[0]


def one_line(a: dict[str, float], b: dict[str, float]) -> bool:
    return a["t"] < b["b"] - 1 and b["t"] < a["b"] - 1


def under(lower: dict[str, float], upper: dict[str, float]) -> bool:
    return lower["t"] >= upper["b"] - 1


def bar(
    count: str = "16 decks", *, select: bool = False, cls: str = "pub", sort: str = "", clear: bool = True
) -> str:
    return sp.results_bar(
        count_html=sp.count_html(count, count_id="n") + (SELECT if select else ""),
        sort_html=sort
        or sp.sort_group(order_name="order", orders=ORDERS, order="updated", order_id="o", dir_name="dir"),
        view_html=sp.view_group("grid"),
        clear_html="<a class='btn sp-clear clr' href='/x'>Clear filters</a>" if clear else "",
        cls=cls,
    )


def panel(inner: str, *, width: int = 0, wrap: str = "") -> str:
    style = f" style='width:{width}px'" if width else ""
    return f"<main class='wrap {wrap}'><section class='panel spanel'{style}>{inner}</section></main>"


@contextmanager
def shown(
    chromium, server: Server, body: str, *, width: int, root: int = 100, height: int = 800
) -> Iterator[object]:
    style = f"html{{font-size:{14 * root // 100}px}}"
    with made_page(
        chromium, server, body, style=style, width=width, height=height, phone=width < 600
    ) as page:
        frame(page)
        frame(page)
        yield page


@contextmanager
def unscripted(chromium, server: Server, body: str, *, width: int, root: int = 100) -> Iterator[object]:
    html = PAGE.format(style=f"html{{font-size:{14 * root // 100}px}}", cls="", scripts="", body=body)
    ctx = chromium.new_context(viewport={"width": width, "height": 800}, java_script_enabled=False)
    try:
        page = ctx.new_page()
        url = f"{server.base}/kept-page"
        page.route(url, lambda route: route.fulfill(status=200, content_type="text/html", body=html))
        open_page(page, url, idle=False)
        yield page
    finally:
        ctx.close()


def colours() -> str:
    group = sp.colours_group(
        label="Colours",
        name="c",
        chosen=(),
        mode_name="cm",
        mode_options=(("incl", "Including these"),),
        mode_value="incl",
    )
    return sp.filter_grid([group])


@pytest.mark.parametrize(("width", "below"), [(500, True), (960, False)])
def test_the_colour_match_moves_under_the_buttons_when_its_group_is_narrow_in_a_wide_window(
    chromium, server: Server, width: int, below: bool
) -> None:
    with shown(chromium, server, panel(colours(), width=width), width=1100) as page:
        pills = box(page, ".colors .pills")
        mode = box(page, ".colors .slot")
        group = box(page, ".colors .in")
        assert under(mode, pills) is below, (pills, mode)
        if below:
            assert mode["w"] >= group["w"] - 1, (group, mode)


def test_the_picker_button_grows_with_a_long_choice(chromium, server: Server) -> None:
    group = sp.pick_group(
        label="Sets",
        name="s",
        options=(("a", "The Brothers of the Northern Mountains Commander Edition"),),
        chosen=("a",),
        none_text="Any set",
    )
    with shown(chromium, server, panel(sp.filter_grid([group]), width=220), width=1000) as page:
        button = box(page, ".pickm-btn")
        words = box(page, ".pickm-btn .v")
        assert words["h"] > 44, words
        assert words["t"] >= button["t"] and words["b"] <= button["b"], (button, words)


@pytest.mark.parametrize("width", [260, 300])
def test_the_sort_controls_of_the_results_bar_stay_one_piece_in_a_narrow_panel(
    chromium, server: Server, width: int
) -> None:
    with shown(chromium, server, panel(bar(), width=width), width=1000) as page:
        assert one_line(box(page, ".rbar .sortw"), box(page, ".rbar .dirw"))


@pytest.mark.parametrize(("root", "breaks"), [(200, True), (100, False)])
def test_large_text_lays_the_results_bar_out_as_a_narrower_panel_does(
    chromium, server: Server, root: int, breaks: bool
) -> None:
    with unscripted(chromium, server, panel(bar(), width=1290), width=1400, root=root) as page:
        assert under(box(page, ".rbar .view"), box(page, ".rbar .g.sort")) is breaks


def test_the_row_under_the_count_is_filled_by_its_controls_without_an_empty_corner(
    chromium, server: Server
) -> None:
    count = "1,234 public decks found by these filters and by the folders you follow"
    sort = sp.sort_group(order_name="order", orders=(("name", "Name"),), order="name", order_id="o")
    body = panel(bar(count, sort=sort, clear=False), width=640)
    with unscripted(chromium, server, body, width=800) as page:
        rbar = box(page, ".rbar")
        cnt = box(page, ".rbar .cnt")
        holder, select = box(page, ".rbar .sortw"), box(page, ".rbar .sortw select")
        assert under(holder, cnt) and abs(holder["r"] - rbar["r"]) <= 1, (rbar, cnt, holder)
        assert select["w"] >= holder["w"] - 1, (holder, select)


def test_in_a_bar_with_select_the_card_size_never_wraps_alone(chromium, server: Server) -> None:
    with unscripted(chromium, server, panel(bar(select=True), width=750), width=1000) as page:
        view = box(page, ".rbar .view")
        assert one_line(view, box(page, ".rbar .g.cardsize")), view
        assert under(view, box(page, ".rbar .g.sort"))


def test_the_card_search_bar_no_longer_breaks_after_sort(chromium, server: Server) -> None:
    sort = sp.sort_group(
        order_name="order", orders=(("name", "Name"),), order="name", order_id="o", dir_name="d"
    )
    body = panel(bar(cls="cards", sort=sort), width=499)
    with unscripted(chromium, server, body, width=700) as page:
        assert one_line(box(page, ".rbar .g.sort"), box(page, ".rbar .view"))


def search_panel(clear: str = "", groups: int = 0, *, precons: bool = False, **over: object) -> str:
    fields = [
        sp.text_group(label=f"Field {i}", name=f"f{i}", value="", input_id=f"f{i}") for i in range(groups)
    ]
    inner = sp.name_row(
        label="Deck name", name="q", value="", placeholder="Name", input_id="q", search_label="Search"
    ) + sp.filters_sheet(
        sp.filter_grid(fields),
        clear_html=clear,
        show_html="<button type='submit' class='btn-primary sp-show'>Show decks</button>",
    )
    return panel(inner + bar(**over), wrap="precons" if precons else "")


def test_on_the_narrowest_phone_filters_sits_beside_the_name_box(chromium, server: Server) -> None:
    with shown(chromium, server, search_panel(), width=344) as page:
        name = box(page, ".sp-name")
        button = box(page, ".fbtn")
        assert one_line(name, button) and button["l"] >= name["r"], (name, button)


@pytest.mark.parametrize("root", [100, 200])
def test_on_a_phone_the_card_size_is_in_the_filters_sheet_only_at_any_text_size(
    chromium, server: Server, root: int
) -> None:
    with shown(chromium, server, search_panel(), width=390, root=root) as page:
        assert not page.locator(".rbar .cardsize").is_visible()
        page.evaluate("() => document.querySelector('.sp-filters').classList.add('open')")
        assert page.locator(".sheet-size .cardsize").is_visible()


def test_on_a_phone_the_view_switch_comes_before_sort_as_on_wider_screens(chromium, server: Server) -> None:
    with shown(chromium, server, search_panel(), width=390) as page:
        view = box(page, ".rbar .view")
        sort = box(page, ".rbar .g.sort")
        assert one_line(view, sort) and view["r"] <= sort["l"], (view, sort)


@pytest.mark.parametrize(
    "made",
    [
        pytest.param({"count": "123 decks in 45 sets", "precons": True}, id="precons-long-count"),
        pytest.param({"select": True}, id="with-select"),
    ],
)
def test_on_a_phone_the_count_takes_the_first_row_and_sort_and_view_the_next(
    chromium, server: Server, made: dict[str, object]
) -> None:
    with shown(chromium, server, search_panel(**made), width=390) as page:
        count = box(page, ".rbar .cnt")
        view = box(page, ".rbar .view")
        sort = box(page, ".rbar .g.sort")
        assert under(view, count) and under(sort, count) and one_line(view, sort), (count, view, sort)
        if made.get("select"):
            assert one_line(count, box(page, ".rbar .cnt + .btn"))


def test_on_the_narrowest_phone_a_long_count_gets_its_own_line(chromium, server: Server) -> None:
    with shown(chromium, server, search_panel(count="About 16 decks"), width=344) as page:
        count = box(page, ".rbar .cnt")
        assert under(box(page, ".rbar .view"), count) and under(box(page, ".rbar .g.sort"), count)


def test_at_large_text_sort_takes_a_row_of_its_own_and_view_fills_the_rest_of_its_line(
    chromium, server: Server
) -> None:
    with shown(chromium, server, search_panel(), width=580, root=200) as page:
        rbar = box(page, ".rbar")
        sort = box(page, ".rbar .g.sort")
        view = box(page, ".rbar .view")
        assert sort["w"] >= rbar["w"] - 1 and under(sort, view), (rbar, sort, view)
        count = box(page, ".rbar .cnt")
        start = count["r"] + 13 if one_line(count, view) else rbar["l"] + 1
        assert view["l"] <= start and abs(view["r"] - rbar["r"]) <= 1, (rbar, count, view)


@pytest.mark.parametrize(("width", "icon_shown"), [(344, False), (390, True)])
def test_on_a_narrow_phone_the_sort_icon_steps_aside_for_the_chosen_order(
    chromium, server: Server, width: int, icon_shown: bool
) -> None:
    with shown(chromium, server, search_panel(), width=width) as page:
        shape = page.evaluate(
            "() => getComputedStyle(document.querySelector('.rbar .g.sort'), '::before').display"
        )
        assert (shape != "none") is icon_shown, shape


def test_at_large_text_the_chosen_order_in_the_binder_wraps_whole(chromium, server: Server) -> None:
    sort = (
        "<span class='g sort'><label class='lbl' for='col-sort'>Sort by</label><span class='sortcw'>"
        "<select id='col-sort' class='sortc' aria-label='Sort by'>"
        "<option>Set release, newest first</option></select></span></span>"
    )
    body = f"<div class='collection'>{panel(bar(sort=sort))}</div>"
    scripts = "<script src='/static/select.js' defer></script>"
    with made_page(
        chromium, server, body, scripts=scripts, style="html{font-size:28px}", width=360, phone=True
    ) as page:
        words = page.locator(".sortcw .msel-txt")
        words.wait_for()
        cut, lines = words.evaluate(
            "e => [e.scrollWidth > e.clientWidth + 1,"
            " e.getBoundingClientRect().height / parseFloat(getComputedStyle(e).lineHeight)]"
        )
        assert not cut and lines > 1.5, (cut, lines)


def test_the_filters_sheets_close_glyph_lines_up_with_the_sheets_right_edge(chromium, server: Server) -> None:
    with shown(chromium, server, search_panel(), width=390) as page:
        page.evaluate("() => document.querySelector('.sp-filters').classList.add('open')")
        head = box(page, ".sp-sheet-head")
        glyph = box(page, ".sp-sheet-head .close svg")
        assert abs(glyph["r"] - head["r"]) <= 1.5, (head, glyph)


def test_a_filters_sheet_fades_into_its_foot_while_more_filters_lie_below(chromium, server: Server) -> None:
    fade = "() => getComputedStyle(document.querySelector('.sp-sheet-foot'), '::before').content"
    with shown(chromium, server, search_panel(groups=14), width=390, height=600) as page:
        page.evaluate("() => document.querySelector('.sp-filters').classList.add('open')")
        page.wait_for_function("() => document.querySelector('.sp-filters.more-end')")
        assert page.evaluate(fade) != "none"
        page.evaluate(
            "() => { const s = document.querySelector('.sp-filters'); s.scrollTop = s.scrollHeight }"
        )
        page.wait_for_function("() => !document.querySelector('.sp-filters.more-end')")
        assert page.evaluate(fade) == "none"


@pytest.mark.parametrize("hidden", [True, False])
def test_clear_filters_in_the_sheet_stays_hidden_while_nothing_is_set(
    chromium, server: Server, hidden: bool
) -> None:
    clear = f"<a class='btn sp-clear' href='/x'{' hidden' if hidden else ''}>Clear filters</a>"
    with shown(chromium, server, search_panel(clear), width=390) as page:
        page.evaluate("() => document.querySelector('.sp-filters').classList.add('open')")
        assert page.locator(".sp-sheet-foot .sp-clear").is_visible() is not hidden
