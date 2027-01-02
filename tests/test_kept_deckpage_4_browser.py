from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest

from .test_kept_binder_hub_browser import chromium, serving
from .test_kept_deckpage_3_browser import (
    LONG_CATEGORY,
    LONG_WORD,
    MANY_WORDS,
    MIDDLE_WORD,
    at,
    box,
    build,
    opener,
)
from .waits import expect, frame, resize, settled

pytest.importorskip("playwright")

__all__ = ["at", "chromium"]

OOZE = f"{LONG_WORD} Ooze"


@pytest.fixture(scope="module")
def plain(chromium: Any, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Callable[..., Any]]:
    s = build(tmp_path_factory.mktemp("vd03plain"), rework=False)
    with serving(s):
        yield opener(chromium, s, s.sign_in_and_link())


def row(page: Any, name: str) -> Any:
    return page.locator(f'.deckview .row[data-card="{name}"]')


def lines(locator: Any) -> int:
    return locator.evaluate(
        "e => { const r = document.createRange(); r.selectNodeContents(e);"
        " return new Set([...r.getClientRects()].map(q => Math.round(q.top))).size; }"
    )


def test_a_checked_list_shrinks_its_text_so_the_results_show_and_typing_grows_it_back(
    at: Callable[..., Any],
) -> None:
    with at("?view=stacks", 1280, zoom=200) as page:
        changes = [{"action": "add", "card_name": f"Test Card {i}", "quantity": 1} for i in range(4)]
        page.route("**/scan/api/resolve", lambda r: r.fulfill(json={"ok": True, "changes": changes}))
        page.locator(".toolbar .addways").click()
        page.locator("[role=menu]:visible [role=menuitem]", has_text="Paste a list").click()
        paste = page.locator(".mtgbox.batchbox")
        area = paste.locator("textarea")
        area.fill("1 Test Card 0")
        before = box(area)["h"]
        paste.locator("button", has_text="Check the list").click()
        expect(paste.locator(".batchlist li")).to_have_count(4)
        settled(page)
        assert box(area)["h"] <= 0.75 * before, (box(area)["h"], before)
        area.press("End")
        area.press_sequentially("\n1 Test Card 1")
        expect(paste.locator(".batchlist li")).to_have_count(0)
        assert box(area)["h"] >= before - 1


@pytest.mark.parametrize("reduced", [False, True])
def test_the_just_added_mark_does_not_animate_when_less_motion_is_asked_for(
    at: Callable[..., Any], reduced: bool
) -> None:
    with at("?view=text", 1280, reduced=reduced) as page:
        page.locator("#quick").fill("Sol Ring")
        page.locator("#quick").press("Escape")
        page.locator("#quick").press("Enter")
        page.locator(".mtgbox button", has_text="Add to deck").click()
        marked = page.locator(".deckview .row.justadded")
        expect(marked).not_to_have_count(0)
        moving = marked.first.evaluate(
            "e => getComputedStyle(e).transitionDuration.split(',').some(d => parseFloat(d) > 0)"
        )
        assert moving is not reduced


HEADS = """es => es.map(h => { const t = h.querySelector('.title'), s = h.closest('.stack');
  const r = t.getBoundingClientRect(), sr = s.getBoundingClientRect();
  const q = document.createRange(); q.selectNodeContents(t);
  return {name: t.textContent.replace(/\\s+/g, ' '), cut: t.scrollWidth - t.clientWidth,
          out: r.right - sr.right,
          lines: new Set([...q.getClientRects()].map(x => Math.round(x.top))).size, wide: sr.width}; })"""


@pytest.mark.parametrize(("width", "size"), [(390, ""), (884, "s")])
def test_a_category_heading_wraps_and_a_very_long_word_breaks_without_widening_its_stack(
    at: Callable[..., Any], width: int, size: str
) -> None:
    with at("?view=stacks", width, zoom=200, size=size) as page:
        heads = {h["name"]: h for h in page.locator(".deckview .stackhead h2").evaluate_all(HEADS)}
        assert all(h["cut"] <= 1 and h["out"] <= 1 for h in heads.values()), heads
        assert heads[LONG_CATEGORY]["lines"] >= 2
        assert len({round(h["wide"]) for h in heads.values()}) == 1, heads


def test_a_heading_word_too_wide_beside_its_menu_takes_the_whole_line(at: Callable[..., Any]) -> None:
    with at("?view=stacks", 320, zoom=300) as page:
        head = page.locator(".deckview .stack[data-group='Enchantment'] .stackhead h2")
        title, menu = head.locator(".title"), head.locator(".kebab")
        expect(menu).to_be_visible()
        expect(head).to_have_class("wide-word")
        assert lines(title) == 1
        t, m, h = box(title), box(menu.locator("svg")), box(head)
        assert t["w"] >= h["w"] - 1, (t, h)
        assert m["y"] >= t["b"] - 4 or m["x"] >= t["r"] - 1, (t, m)


def test_in_a_stack_narrower_than_its_words_the_not_in_deck_tag_wraps_instead_of_being_cut(
    at: Callable[..., Any],
) -> None:
    with at("?view=stacks", 320, zoom=400) as page:
        tag = page.locator(".stackhead .outtag")
        expect(tag).to_be_visible()
        assert lines(tag) >= 2
        assert tag.evaluate("e => e.scrollWidth - e.clientWidth") <= 1
        assert box(tag)["r"] <= box(page.locator(".stack:has(.outtag)"))["r"] + 1


def test_holding_a_category_head_selects_no_text_under_the_finger(at: Callable[..., Any]) -> None:
    selected = "() => String(getSelection()).trim()"
    with at("?view=stacks", 1280) as page:
        head = page.locator(".deckview .stack[data-group='Creature'] .stackhead")
        head.locator(".meta").dblclick(position={"x": 8, "y": 8})
        assert page.evaluate(selected) != ""
        page.evaluate("() => getSelection().removeAllRanges()")
        head.locator(".title").dblclick()
        assert page.evaluate(selected) == ""


@pytest.mark.parametrize(("width", "zoom"), [(1280, 100), (1290, 150)])
def test_add_category_takes_the_whole_row_under_the_stacks(
    plain: Callable[..., Any], width: int, zoom: int
) -> None:
    with plain("?view=stacks", width, zoom=zoom, size="s") as page:
        button = page.locator(".deckview .addcat")
        expect(button).to_be_visible()
        view = box(page.locator(".deckview"))
        stack = box(page.locator(".deckview .stack"))
        assert stack["w"] < view["w"] / 3
        assert button.evaluate("e => e.scrollWidth - e.clientWidth") <= 1
        assert box(button)["w"] >= view["w"] - 2, (box(button), view)


def test_text_view_categories_flow_down_columns_leaving_no_hole_under_a_short_one(
    at: Callable[..., Any],
) -> None:
    with at("?view=text", 1280) as page:
        stacks = page.locator(".deckview.text .stack").evaluate_all(
            "es => es.map(e => { const r = e.getBoundingClientRect();"
            " return [Math.round(r.left), r.top, r.bottom]; })"
        )
        columns: dict[int, list[tuple[float, float]]] = {}
        for x, top, bottom in stacks:
            columns.setdefault(x, []).append((top, bottom))
        assert len(columns) >= 2 and len(stacks) > len(columns) + 1
        gaps = [b[0] - a[1] for c in columns.values() for a, b in zip(sorted(c), sorted(c)[1:], strict=False)]
        assert gaps and max(gaps) <= 24, gaps


LOOK = """e => { const rgb = c => c.match(/[\\d.]+/g).map(Number);
  const lum = c => { const [r, g, b] = c.slice(0, 3).map(v => { v /= 255;
      return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  let fade = 1, under = null;
  for (let n = e; n; n = n.parentElement) {
    const s = getComputedStyle(n); fade *= parseFloat(s.opacity);
    const bg = rgb(s.backgroundColor);
    if (!under && (bg.length < 4 || bg[3] > 0)) under = bg;
  }
  under = under || [255, 255, 255];
  const ink = rgb(getComputedStyle(e).color).slice(0, 3)
    .map((v, i) => v * fade + under[i] * (1 - fade));
  const a = lum(ink), b = lum(under);
  return {ratio: (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05), color: getComputedStyle(e).color}; }"""


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_a_side_row_is_quieter_by_colour_and_its_set_code_stays_readable(
    at: Callable[..., Any], theme: str
) -> None:
    with at("?view=text", 1280, theme=theme) as page:
        side = page.locator(".deckview .row.side").first
        main = page.locator(".deckview .row:not(.side)").first
        code = side.locator(".set").evaluate(LOOK)
        assert code["ratio"] >= 4.5, code
        assert side.locator(".name").evaluate(LOOK)["color"] != main.locator(".name").evaluate(LOOK)["color"]


def test_every_name_in_a_list_starts_at_the_same_place_dots_or_not(at: Callable[..., Any]) -> None:
    with at("?view=text", 1280) as page:
        rows = page.locator(".deckview .stack[data-group='Creature'] .row").evaluate_all(
            "es => es.map(e => [!!e.querySelector('.tagdot'),"
            " e.querySelector('.name').getBoundingClientRect().left])"
        )
        assert {marked for marked, _ in rows} == {True, False}
        assert max(x for _, x in rows) - min(x for _, x in rows) <= 0.5, rows


def test_in_a_narrow_list_the_mana_cost_goes_under_the_name_which_keeps_its_width(
    at: Callable[..., Any],
) -> None:
    with at("?view=text", 390, zoom=200) as page:
        item = row(page, OOZE)
        name, cost, whole = box(item.locator(".name")), box(item.locator(".mc")), box(item)
        assert cost["y"] >= name["b"] - 1, (name, cost)
        assert cost["x"] >= name["x"] - 1
        assert name["w"] >= 0.75 * whole["w"], (name, whole)


def test_a_list_narrow_in_its_own_text_keeps_set_and_price_and_the_name_whole(
    at: Callable[..., Any],
) -> None:
    with at("?view=text", 1280) as page:
        expect(row(page, "Forest").locator(".set")).to_be_visible()
        expect(row(page, "Forest").locator(".price")).to_have_count(1)
    with at("?view=text", 620, zoom=200) as page:
        expect(row(page, "Forest").locator(".name")).to_be_visible()
        expect(row(page, "Forest").locator(".set")).to_be_visible()
        expect(row(page, "Forest").locator(".price")).to_have_count(1)
        name = row(page, "Forest").locator(".name")
        assert name.evaluate("e => e.scrollWidth <= e.clientWidth + 1")


def test_a_name_wider_than_its_cell_takes_it_whole_and_the_dot_drops_under_it(
    at: Callable[..., Any],
) -> None:
    with at("?view=text", 390, zoom=200) as page:
        item = row(page, MIDDLE_WORD)
        word = item.locator(".name").evaluate(
            "e => { const r = document.createRange(); r.selectNodeContents(e);"
            " return [...r.getClientRects()].reduce((sum, q) => sum + q.width, 0); }"
        )
        around = 390 - box(item.locator(".n"))["w"]
        resize(page, {"width": round(word + around + 8), "height": 900})
        cell, name, dot = (box(item.locator(s)) for s in (".n", ".name", ".tagdot"))
        assert lines(item.locator(".name")) == 1
        assert name["w"] >= cell["w"] - 12, (name, cell)
        assert dot["y"] >= name["b"] - 1, (name, dot)


def test_a_name_of_several_words_wraps_beside_its_dot_so_nothing_drops_under_it(
    at: Callable[..., Any],
) -> None:
    with at("?view=text", 390, zoom=200) as page:
        item = row(page, MANY_WORDS)
        name, dot = box(item.locator(".name")), box(item.locator(".tagdot"))
        assert lines(item.locator(".name")) >= 2
        assert dot["y"] < name["b"] - 1 and dot["b"] > name["y"] + 1, (name, dot)


def test_no_hover_picture_opens_on_a_list_row_while_a_card_is_dragged(
    at: Callable[..., Any],
) -> None:
    with at("?view=text", 1280) as page:
        item = row(page, "Island")
        item.scroll_into_view_if_needed()
        item.locator(".q").hover()
        expect(item.locator(".hover")).to_be_visible()
        start = box(item.locator(".q"))
        page.mouse.down()
        page.mouse.move(start["x"] + 30, start["y"] + 4, steps=4)
        expect(page.locator(".deckview.carddrag")).to_have_count(1)
        page.mouse.move(start["x"] + 2, start["y"] + 4, steps=4)
        frame(page)
        assert item.evaluate("e => e.matches(':hover')")
        expect(item.locator(".hover")).to_be_hidden()
        page.mouse.up()


def test_a_chosen_card_carries_a_check_mark_that_a_focused_card_does_not(at: Callable[..., Any]) -> None:
    mark = "e => getComputedStyle(e, '::after').content.replace(/[\"']/g, '').trim()"
    with at("?view=stacks", 1280) as page:
        page.locator(".toolbar .pickstart, .bulkbar .pickstart").first.click()
        cards = page.locator(".deckview .stack[data-group='Creature'] .c")
        cards.last.click()
        expect(page.locator(".deckview .c.picked")).to_have_count(1)
        cards.first.focus()
        assert cards.last.evaluate(mark) not in ("", "none", "normal")
        assert cards.first.evaluate(mark) in ("none", "normal")


ADRIFT = """us => us.flatMap(u => { const head = [...u.querySelectorAll('.th > span')];
  return [...u.querySelectorAll(':scope > .row')].flatMap(row => ['q', 'mv', 'mc']
    .map((cls, i) => [cls, head.find(h => h.classList.contains(cls)), row.querySelector('.' + cls)])
    .filter(([, h, c]) => h && c && h.getClientRects().length && c.getClientRects().length)
    .map(([cls, h, c]) => [row.dataset.card, cls,
      h.getBoundingClientRect().left - c.getBoundingClientRect().left])
    .filter(x => Math.abs(x[2]) > 1)); })"""


@pytest.mark.parametrize(("width", "zoom"), [(390, 100), (1280, 100)])
def test_every_value_of_the_table_sits_under_its_heading(
    at: Callable[..., Any], width: int, zoom: int
) -> None:
    with at("?view=table", width, zoom=zoom) as page:
        lists = page.locator(".deckview.table ul.rows")
        expect(lists.locator(".th > .mv").first).to_be_visible()
        assert lists.evaluate_all(ADRIFT) == []


def test_the_table_folds_by_its_own_width_in_text_so_large_text_never_crushes_the_name(
    at: Callable[..., Any],
) -> None:
    with at("?view=table", 1280) as page:
        expect(row(page, "Forest").locator(".ty")).to_be_visible()
    with at("?view=table", 1200, zoom=200) as page:
        item = row(page, "Forest")
        name = box(item.locator(".n"))
        others = [box(item.locator(s))["w"] for s in (".ty", ".mv", ".mc", ".set", ".price")]
        assert name["w"] >= 2 * max(others), (name, others)
        plain = box(item)["h"]
        for long in ("Simic Growth Chamber", "Terramorphic Expanse"):
            assert box(row(page, long))["h"] <= plain + 1, long
        expect(item.locator(".ty")).to_be_visible()


def test_a_narrow_table_keeps_its_header_and_mana_value_and_moves_only_the_cost(
    at: Callable[..., Any],
) -> None:
    with at("?view=table", 390, zoom=200) as page:
        stack = page.locator(".deckview.table ul.rows").first
        expect(stack.locator(".th")).to_be_visible()
        expect(stack.locator(".th > .mv")).to_be_visible()
        item = row(page, MIDDLE_WORD)
        expect(item.locator(".mv")).to_be_visible()
        name, cost, mv = (box(item.locator(s)) for s in (".n", ".mc", ".mv"))
        assert cost["y"] >= name["y"] + 0.8 * name["h"], (name, cost)
        assert abs(cost["x"] - name["x"]) <= 1
        assert mv["x"] >= name["r"] - 1 or mv["y"] >= name["y"] + 0.8 * name["h"], (name, mv)
        assert mv["r"] >= cost["r"] and mv["x"] >= cost["r"] - 1, (cost, mv)
