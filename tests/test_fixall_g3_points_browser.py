from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from .test_fixall_g3_browser import _printings, at, chromium, site
from .test_kept_binder_hub_browser import boxes
from .waits import expect, frame, settled

__all__ = ["at", "chromium", "site"]

At = Callable[..., Any]


OWNED = """() => document.querySelectorAll('li.row .name').forEach((n, i) => { if (i % 2) return;
  const d = document.createElement('span'); d.className = 'owned'; n.after(d); })"""
COVERED = """() => [...document.querySelectorAll('.deckview.stacks .c')].filter(c => {
  if (!c.offsetWidth || !c.querySelector(':scope > .ph .nm')) return false;
  c.scrollIntoView({block: 'center', behavior: 'instant'});
  const g = document.createRange(); g.selectNodeContents(c.querySelector('.ph .nm'));
  const r = g.getBoundingClientRect(), e = document.elementFromPoint(r.left + 4, r.bottom - 3);
  return !e || !c.contains(e); }).map(c => c.dataset.card)"""
MARK = """() => document.querySelectorAll('.deckview.stacks .c').forEach(c => {
  if (c.querySelector(':scope > .owned')) return;
  const d = document.createElement('span'); d.className = 'owned'; c.append(d); })"""


def _wide(found: list[dict[str, float]]) -> list[float]:
    return [round(b["r"] - b["x"], 1) for b in found]


def _rows(found: list[dict[str, float]]) -> list[list[dict[str, float]]]:
    rows: list[list[dict[str, float]]] = []
    for b in sorted(found, key=lambda b: (b["y"], b["x"])):
        if rows and abs(rows[-1][0]["y"] - b["y"]) < 4:
            rows[-1].append(b)
        else:
            rows.append([b])
    return rows


def _even(found: list[dict[str, float]]) -> None:
    for row in _rows(found):
        assert max(_wide(row)) - min(_wide(row)) <= 1.5, [_wide(r) for r in _rows(found)]


@pytest.mark.parametrize(
    ("width", "zoom", "rows"), [(1280, 100, 1), (984, 100, 1), (720, 200, 2), (600, 200, 2), (1280, 200, 2)]
)
def test_the_social_buttons_of_a_deck_have_equal_parts(at: At, width: int, zoom: int, rows: int) -> None:
    with at("/decks/42", width, zoom=zoom) as page:
        found = boxes(page, ".banner .social > .soc")
        assert len(found) == 4
        _even(found)
        assert len(_rows(found)) == rows


def test_every_row_of_the_deck_buttons_fills_the_banner(at: At) -> None:
    with at("/decks/42", 984) as page:
        head = boxes(page, ".banner .social")[0]
        found = boxes(page, ".banner .controls .primary :is(a.btn, summary.btn, button.btn)")
        for row in _rows(found):
            assert abs(row[0]["x"] - head["x"]) < 2 and abs(row[-1]["r"] - head["r"]) < 2, row
        _even(found)


@pytest.mark.parametrize(
    ("width", "zoom"), [(1280, 100), (1280, 200), (884, 100), (884, 200), (390, 100), (390, 200)]
)
def test_the_buttons_of_a_printing_share_their_row(at: At, width: int, zoom: int) -> None:
    with at("/decks/42", width, zoom=zoom) as page:
        _printings(page)
        if width < 900:
            page.locator(".pptile").first.click()
            settled(page)
        for watched in (False, True):
            if watched:
                page.locator(".ppwatch").click()
                expect(page.locator(".ppwatched")).to_be_visible()
                frame(page)
            _even(boxes(page, ".ppacts > *"))
            use, rest = boxes(page, ".ppuse")[0], boxes(page, ".ppacts > :not(.ppuse)")
            for b in rest:
                same = abs(b["y"] - use["y"]) < 4
                assert b["r"] < use["x"] if same else b["y"] > use["y"], (use, b)


@pytest.mark.parametrize(
    ("width", "height", "zoom"),
    [(1280, h, 100) for h in (720, 800, 900, 950, 1000, 1200)]
    + [(1280, 900, 200), (1280, 1080, 200), (1024, 900, 200)],
)
def test_the_printings_use_the_height_of_the_window(at: At, width: int, height: int, zoom: int) -> None:
    with at("/decks/42", width, height=height, zoom=zoom) as page:
        _printings(page)
        prices, big = boxes(page, ".pppreview .ppprices")[0], boxes(page, ".pppreview .ppbig")[0]
        assert prices["b"] <= boxes(page, ".ppacts")[0]["y"] + 1
        assert prices["b"] <= height and (big["b"] <= prices["y"] or big["r"] <= prices["x"])
        assert boxes(page, ".printpick .ppbox")[0]["b"] >= height - 90


@pytest.mark.parametrize(
    ("width", "height", "zoom"),
    [
        (1280, 720, 100),
        (1024, 768, 100),
        (1280, 900, 100),
        (1280, 1000, 100),
        (1280, 900, 200),
        (1024, 900, 200),
    ],
)
def test_every_finish_of_a_printing_can_be_picked(at: At, width: int, height: int, zoom: int) -> None:
    with at("/decks/42", width, height=height, zoom=zoom) as page:
        _printings(page)
        page.locator(".pptile", has_text="Etched").first.click()
        for watched in (False, True):
            if watched:
                page.locator(".ppwatch").click()
                expect(page.locator(".ppwatched")).to_be_visible()
            settled(page)
            page.locator(".pppreview").evaluate("e => { e.scrollTop = 0; }")
            price = boxes(page, ".pppreview .ppprices dd")[0]
            assert price["b"] <= boxes(page, ".ppacts")[0]["y"] + 1, (watched, price)
            for n in range(page.locator(".pppreview .ppfin").count()):
                page.locator(".pppreview .ppfin").nth(n).click(timeout=3000)
            assert n == 2


def test_the_prices_of_a_row_of_printings_stand_level(at: At) -> None:
    for width in (884, 1280):
        with at("/decks/42", width) as page:
            _printings(page)
            tiles = boxes(page, ".pptile")
            prices = boxes(page, ".pptile .ppprice")
            gaps = [round(t["b"] - p["b"]) for t, p in zip(tiles, prices, strict=True)]
            assert max(gaps) - min(gaps) <= 1, gaps


@pytest.mark.parametrize(("width", "zoom"), [(1280, 200), (884, 200), (320, 200)])
def test_the_formats_of_a_card_stand_beside_their_label(at: At, width: int, zoom: int) -> None:
    with at("/decks/42", width, zoom=zoom) as page:
        page.evaluate(
            "() => window.MtgCardView.open("
            "{name: 'Sol Ring', text: 'x', artist: 'A', legal: 'commander,duel'})"
        )
        page.locator(".cardview.open .legal .chips > *").first.wait_for()
        tops = page.evaluate(
            "() => { const d = document.querySelector('.cardview dd.legal'), t = d.previousElementSibling;"
            " return [t, d].map(e => e.getBoundingClientRect()).map(r => [r.top, r.right, r.left]); }"
        )
        assert tops[1][2] >= tops[0][1] or (width == 320 and tops[1][0] > tops[0][0]), tops
        edge = boxes(page, ".cardview .facts")[0]["r"]
        assert all(b["r"] <= edge + 1 for b in boxes(page, ".cardview .legal .chips > *"))


def test_the_red_words_of_the_viewer_have_the_weight_of_their_neighbours(at: At) -> None:
    with at("/decks/42?view=text", 1280) as page:
        page.locator("li.row", has_text="Sol Ring").first.click()
        red = page.locator(".cardview.open .acts .btn-outline-danger")
        red.wait_for()
        weights = page.evaluate(
            "() => [...document.querySelectorAll('.cardview .acts > :is(button, a)')]"
            ".map(e => getComputedStyle(e).fontWeight)"
        )
        assert len(weights) > 2 and len(set(weights)) == 1, weights


def test_a_printing_with_one_finish_names_it_once(at: At) -> None:
    with at("/decks/42", 1280) as page:
        _printings(page)
        said = page.locator(".pppreview .ppinfo").inner_text().split()
        assert said.count("Normal") == 1
        page.locator(".pptile", has_text="Etched").first.hover()
        expect(page.locator(".pppreview .ppchips")).to_contain_text("Etched")


@pytest.mark.parametrize("width", [390, 1280])
def test_a_failed_printings_notice_has_the_whole_row(at: At, width: int) -> None:
    with at("/decks/42", width, zoom=200) as page:
        page.route("**/scan/api/**", lambda r: r.abort())
        page.evaluate("() => window.MtgPrintPick.open({name: 'Sol Ring', onPick: () => {}})")
        page.locator(".ppstatus.error").wait_for()
        settled(page)
        assert _wide(boxes(page, ".ppstatus.error"))[0] >= _wide(boxes(page, ".printpick .ppcount"))[0] - 1


def test_a_lone_count_has_no_full_stop(at: At) -> None:
    with at("/decks/42", 1280) as page:
        _printings(page)
        assert page.locator(".ppstatus").inner_text().endswith("hidden.")
        page.locator(".printpick .ppsw input, .printpick input[type=checkbox]").first.evaluate(
            "e => e.click()"
        )
        expect(page.locator(".ppstatus")).to_have_text("13 printings")


def test_the_pane_shows_a_printing_that_the_filters_left(at: At) -> None:
    with at("/decks/42", 1280) as page:
        _printings(page)
        page.locator(".pptile", has_text="FRC #21").click()
        page.mouse.move(5, 5)
        page.locator(".ppsearch input").fill("list")
        expect(page.locator(".pptile")).to_have_count(1)
        expect(page.locator(".pppreview h3")).to_have_text("The List")
        page.locator(".ppsearch input").fill("")
        expect(page.locator(".pppreview h3")).to_have_text("Reality Fracture Commander")


@pytest.mark.parametrize("width", [390, 360])
def test_a_deck_check_reads_across_the_panel_at_double_text(at: At, width: int) -> None:
    with at("/decks/42", width, zoom=200) as page:
        lines = page.evaluate(
            """() => [...document.querySelectorAll('.checks li')].map(li => {
              const b = li.querySelector('b').getBoundingClientRect(), r = li.getBoundingClientRect(),
                s = li.querySelector(':scope > span').getBoundingClientRect();
              return [s.top >= b.bottom - 2, s.width / r.width]; })"""
        )
        assert lines and all(under and part > 0.95 for under, part in lines), lines


@pytest.mark.parametrize("view", ["text", "brewer"])
@pytest.mark.parametrize(("width", "zoom"), [(1280, 100), (720, 200), (390, 200)])
def test_dot_then_foil_right_after_the_name(at: At, view: str, width: int, zoom: int) -> None:
    with at(f"/decks/42?view={view}", width, zoom=zoom) as page:
        page.evaluate(OWNED)
        frame(page)
        order = page.evaluate(
            """() => [...document.querySelectorAll('li.row')].filter(r => r.querySelector('.owned')
              && r.querySelector('.finish')).map(r => ['.name', '.owned', '.finish'].map(s => {
              const b = r.querySelector(s).getBoundingClientRect();
              return [b.left, b.right, (b.top + b.bottom) / 2]; }))"""
        )
        assert order
        for name, dot, foil in order:
            assert name[0] < dot[0] and name[2] <= dot[2] + 2, (name, dot, foil)
            assert dot[1] <= foil[0] if abs(dot[2] - foil[2]) < 4 else dot[2] < foil[2], (dot, foil)


def test_the_numbers_of_a_row_of_tiles_stand_level(at: At) -> None:
    for width in (600, 720, 984, 1280):
        with at("/decks/42/compare?with=50", width) as page:
            page.locator(".wdg .lab").first.evaluate(
                "e => { e.textContent = 'Not in this deck now at all '.repeat(3); }"
            )
            frame(page)
            page.locator(".ui-widgets").evaluate("e => { e.style.width = (e.offsetWidth - 1) + 'px'; }")
            frame(page)
            frame(page)
            tiles, numbers = boxes(page, ".ui-widgets > .wdg"), boxes(page, ".ui-widgets > .wdg > .lab + *")
            for row in _rows(tiles):
                near = [n["y"] for n in numbers if row[0]["y"] <= n["y"] < row[0]["b"]]
                assert len(near) == len(row) and max(near) - min(near) <= 1, near


def test_opening_the_pasted_list_clears_the_other_deck(at: At) -> None:
    with at("/decks/42/compare?with=50", 1280) as page:
        other, fold = page.locator("#cmp-with"), page.locator(".cmp-form details.fold > summary")
        assert other.input_value() == "50"
        fold.click()
        expect(other).to_have_value("")
        fold.click()
        expect(other).to_have_value("50")


@pytest.mark.parametrize(("width", "zoom"), [(1280, 200), (720, 200), (390, 200)])
def test_a_brewer_cost_and_its_marks_stand_together(at: At, width: int, zoom: int) -> None:
    with at("/decks/42?view=brewer", width, zoom=zoom) as page:
        page.evaluate(
            """() => document.querySelectorAll('.row.brew .n .mc').forEach(m => {
              m.innerHTML = '<span class="mana"><i class="pip">1</i></span>'; })"""
        )
        frame(page)
        rows = page.evaluate(
            """() => [...document.querySelectorAll('.row.brew .n')].map(n => { const at = s => {
              const e = n.querySelector(s); return e && e.getBoundingClientRect(); };
              const a = at('.name'), m = at('.mc'), d = at('.owned');
              return {name: n.querySelector('.name').textContent,
                room: n.getBoundingClientRect().right - a.right,
                need: m.width + (d ? d.width + 10 : 0) + (at('.finish') ? 40 : 0) + 12, one: a.height < 50,
                beside: m.top < a.bottom - 2,
                dot: d ? (d.left >= a.right - 1 && d.top < a.bottom)
                  || (Math.abs(d.top + d.height / 2 - m.top - m.height / 2) < 14
                    && m.left >= d.right - 1) : true}; })"""
        )
        assert all(r["dot"] for r in rows), [r for r in rows if not r["dot"]]
        short = [r for r in rows if r["one"] and r["room"] > r["need"]]
        assert short and all(r["beside"] for r in short), [r for r in short if not r["beside"]]


def test_the_card_size_stands_at_the_end_of_its_row(at: At) -> None:
    with at("/decks/42?view=grid", 1280, zoom=200) as page:
        size = boxes(page, ".toolbar .field.cardsize .sizeseg")[0]
        assert abs(size["r"] - boxes(page, ".toolbar .views")[0]["r"]) < 2
        label = boxes(page, ".toolbar .field.cardsize > :first-child")[0]
        assert abs(label["x"] - boxes(page, ".toolbar .cardsize .sizeseg")[0]["x"]) < 2


@pytest.mark.parametrize("width", [884, 1280])
def test_add_category_is_a_bar_under_the_stacks(at: At, width: int) -> None:
    with at("/decks/42?view=stacks", width) as page:
        bar, all_ = boxes(page, ".deckview > .addcat")[0], boxes(page, ".deckview .stack")
        assert bar["y"] >= max(s["b"] for s in all_) - 1
        assert bar["r"] - bar["x"] >= max(s["r"] for s in all_) - min(s["x"] for s in all_) - 2


@pytest.mark.parametrize(("width", "zoom"), [(720, 200), (640, 200), (600, 200), (390, 100)])
def test_a_land_row_is_one_line_with_room_for_a_finger(at: At, width: int, zoom: int) -> None:
    with at("/decks/42?view=text", width, zoom=zoom) as page:
        row = page.locator("li.row", has_text="Coral Atoll")
        name, price = row.locator(".name").bounding_box(), row.locator(".price").bounding_box()
        assert name and price and price["y"] < name["y"] + name["height"]
        assert row.evaluate("e => e.offsetHeight") >= (44 if width < 600 else 30)


@pytest.mark.parametrize(
    ("width", "zoom", "stacked"), [(1280, 200, False), (884, 100, False), (390, 200, True)]
)
def test_the_two_buttons_of_a_goldfish_notice_stand_right(
    at: At, width: int, zoom: int, stacked: bool
) -> None:
    with at("/decks/42/goldfish", width, zoom=zoom) as page:
        note = boxes(page, ".gf-solo")[0]
        found = boxes(page, ".gf-solo .gf-acts :is(button, .btn)")
        assert len(found) == 2
        assert note["r"] - max(b["r"] for b in found) <= 30
        _even(found)
        run = boxes(page, ".gf-solo .gf-acts button[data-busy-label]")[0]
        assert run["y"] == min(b["y"] for b in found) if stacked else run["x"] == max(b["x"] for b in found)


def test_a_cost_on_an_empty_picture_place_has_a_dark_ring(at: At) -> None:
    with at("/decks/42?view=grid", 1280) as page:
        ring = page.locator(".deckview .ph .mana .pip").first.evaluate("e => getComputedStyle(e).boxShadow")
        assert ring.startswith("rgba(0, 0, 0,") and ring.endswith("0px 0px 0px 1px")


def test_the_side_of_the_stats_has_one_gap_and_one_row_height(at: At) -> None:
    with at("/decks/42", 1280) as page:
        gaps = page.evaluate(
            """() => [...document.querySelectorAll('.stats .side h3')].map(h => {
              let p = h; while (!p.previousElementSibling) p = p.parentElement;
              return Math.round(h.getBoundingClientRect().top - p.previousElementSibling
                .getBoundingClientRect().bottom); })"""
        )
        assert len(gaps) >= 4 and max(gaps) - min(gaps) <= 3, gaps
        rows = page.evaluate(
            "() => [...document.querySelectorAll('.stats .side table.qty tbody tr')]"
            ".filter(r => r.offsetHeight).map(r => Math.round(r.getBoundingClientRect().height))"
        )
        assert rows and max(rows) - min(rows) <= 2, rows


@pytest.mark.parametrize(("width", "zoom"), [(1280, 100), (820, 200)])
def test_the_odds_sentence_runs_on_after_its_first_field(at: At, width: int, zoom: int) -> None:
    with at("/decks/42", width, zoom=zoom) as page:
        first, many = boxes(page, ".oddsform .say .msel-btn")[0], boxes(page, ".oddsform .say input")[0]
        assert abs(first["y"] - many["y"]) <= 3 and many["x"] > first["r"]
        lines = page.evaluate(
            """() => { const say = document.querySelector('.oddsform .say');
              const w = document.createTreeWalker(say, 4);
              const g = document.createRange(), out = []; let n;
              while ((n = w.nextNode())) {
                if (!n.data.trim() || n.parentElement.closest('.msel-btn, select')) continue;
                g.selectNodeContents(n); for (const r of g.getClientRects()) if (r.width > 4)
                  out.push(r.bottom); }
              return out; }"""
        )
        near = [abs(a - b) for a in lines for b in lines if abs(a - b) < 15]
        assert max(near) <= 1, lines


def test_a_deck_row_has_no_short_line_above_its_tags(at: At) -> None:
    for width in (390, 884):
        with at("/decks?view=list", width) as page:
            edge = page.evaluate(
                "() => [...document.querySelectorAll('ul.decklist.list .tags')]"
                ".map(e => getComputedStyle(e).borderTopWidth)"
            )
            assert edge and set(edge) == {"0px"}


def test_an_unread_price_line_ends_with_a_full_stop(at: At) -> None:
    with at("/decks/42?view=text", 1280) as page:
        page.locator("li.row", has_text="Sol Ring").first.click()
        page.locator(".cardview.open button", has_text="Price history").click()
        said = page.locator(".cardview.open .prices")
        expect(said).to_contain_text("next daily check.")


def test_the_empty_comments_say_why_the_link_stands_there(at: At) -> None:
    with at("/decks/50", 1280) as page:
        page.locator(".comments").scroll_into_view_if_needed()
        expect(page.locator(".comments .ui-empty .d")).to_contain_text("The same thread is on Archidekt")


def test_a_wrapped_trail_keeps_its_last_name_and_mark_together(at: At) -> None:
    with at("/forum/Archidekt/General", 390, zoom=200) as page:
        nav, last = boxes(page, ".fm .crumbs")[0], boxes(page, ".fm .crumbs a")[-1]
        assert last["r"] - last["x"] < (nav["r"] - nav["x"]) * 0.7
        mark = boxes(page, ".fm .crumbs [aria-hidden=true]")[-1]
        assert abs((mark["y"] + mark["b"]) - (last["y"] + last["b"])) < 6 and mark["r"] <= last["x"]


@pytest.mark.parametrize(("width", "zoom"), [(1280, 100), (390, 100), (390, 200)])
def test_the_forum_buttons_keep_their_width_at_the_right(at: At, width: int, zoom: int) -> None:
    for path, sel in (("/forum/Archidekt/General", ".fm-why"), ("/forum/thread/700002", ".fm .phead")):
        with at(path, width, zoom=zoom) as page:
            row, press = boxes(page, sel)[0], boxes(page, f"{sel} .btn")[0]
            assert abs(row["r"] - press["r"]) < 2 and (
                sel == ".fm .phead" and width < 600 or press["r"] - press["x"] < (row["r"] - row["x"]) * 0.95
            )


def test_the_numbers_of_the_forum_end_at_the_right(at: At) -> None:
    with at("/forum", 1280) as page:
        sides = page.evaluate(
            "() => [...document.querySelectorAll('.fm-n')].map(e => getComputedStyle(e).textAlign)"
        )
        assert sides and set(sides) == {"right"}


def test_opened_rulings_have_no_gap_above_their_first_heading(at: At) -> None:
    with at("/decks/42?view=text", 1280) as page:
        page.locator("li.row", has_text="Sol Ring").first.click()
        page.locator(".cardview.open").wait_for()
        gap = page.evaluate(
            "() => { const r = document.createElement('div'); r.className = 'rulings';"
            " r.innerHTML = '<div class=\"pv-owned\"><h4>In your decks</h4></div>';"
            " document.querySelector('.cardview .info').appendChild(r);"
            " return parseFloat(getComputedStyle(r.querySelector('h4')).marginTop); }"
        )
        assert gap == 0


@pytest.mark.parametrize(("width", "zoom"), [(1280, 100), (390, 100), (884, 200)])
def test_a_filtered_stack_covers_no_name(at: At, width: int, zoom: int) -> None:
    with at("/decks/42?view=stacks", width, zoom=zoom) as page:
        page.evaluate(MARK)
        settled(page)
        assert page.evaluate(COVERED) == []
        page.locator(".toolbar .filter input").evaluate(
            "e => { e.value = 'e'; e.dispatchEvent(new Event('input', {bubbles: true})); }"
        )
        settled(page)
        frame(page)
        assert page.evaluate(
            "() => [...document.querySelectorAll('.c')].some(c => c.style.display === 'none')"
        )
        assert page.evaluate(COVERED) == []


@pytest.mark.parametrize(("width", "zoom"), [(344, 200), (390, 100)])
def test_an_opened_stack_is_taller(at: At, width: int, zoom: int) -> None:
    with at("/decks/42?view=stacks", width, zoom=zoom) as page:
        page.evaluate(MARK)
        settled(page)
        pile = page.locator(".deckview.stacks .cards").nth(2)
        before = pile.evaluate("e => e.offsetHeight / e.querySelectorAll('.c').length")
        pile.evaluate("e => e.classList.add('fanned')")
        frame(page)
        assert pile.evaluate("e => e.offsetHeight / e.querySelectorAll('.c').length") - before >= 6


def test_a_lost_answer_of_a_comment_names_the_comment(at: At) -> None:
    with at("/decks/42", 1280) as page:
        page.route("**/social/api/**", lambda r: r.abort() if r.request.method == "POST" else r.fallback())
        page.locator("#ctext").fill("Nice deck")
        page.locator(".newcomment button[type=submit]").click()
        page.locator(".newcomment > .confirmbar button", has_text="Post").click()
        said = page.locator(".newcomment .notice.error")
        expect(said).to_contain_text("it is not known whether the comment was posted")
        expect(said).to_contain_text("Your text is still in the box.")
        page.locator("[data-social=vote]").click()
        page.locator(".banner .social .confirm .btn-primary").click()
        expect(page.locator(".banner .social .note")).to_contain_text(
            "not known whether the like was changed"
        )


def test_a_fixed_deck_fault_leaves_the_description_of_the_button(at: At) -> None:
    with at("/forum/thread/700007", 1280) as page:
        page.locator("#fm-contest .btn", has_text="Enter a deck…").click()
        page.wait_for_function("() => !document.querySelector('#enter select[name=deck]').disabled")
        page.locator("button[form=fm-enter-f]").click()
        press = page.locator("#enter [aria-describedby*=err]")
        assert press.count() == 1
        page.locator("#enter select[name=deck]").evaluate(
            "e => { e.selectedIndex = 1; e.dispatchEvent(new Event('change', {bubbles: true})); }"
        )
        assert press.count() == 0


def test_a_long_member_name_never_widens_the_deck_page(at: At) -> None:
    with at("/decks/42", 344, zoom=200) as page:
        pub = page.locator(".newcomment .pub")
        pub.evaluate("(e) => { e.lastChild.textContent = 'Public under ' + 'W'.repeat(40) + '.'; }")
        frame(page)
        assert page.evaluate("() => document.documentElement.scrollWidth - innerWidth") <= 0
        assert pub.evaluate("e => e.scrollWidth - e.clientWidth") <= 0


def test_a_binder_that_is_still_read_says_no_false_none(at: At) -> None:
    with at("/decks/42", 1280) as page:
        held: list[Any] = []
        hold = [True]
        page.route("**/collection/api/rows?*", lambda r: held.append(r) if hold else r.fallback())
        _printings(page)
        mine, all_ = (page.locator(f".ppscope [data-scope={s}]") for s in ("mine", "all"))
        mine.click()
        all_.click()
        mine.click()
        assert "atch" not in page.locator(".ppstatus").inner_text()
        assert page.locator(".ppempty:visible").count() == 0
        hold.clear()
        for r in held:
            r.continue_()
        expect(page.locator(".pptile", has_text="CMR #472")).to_be_visible()


def test_a_card_with_two_equal_faces_is_named_once(at: At) -> None:
    with at("/decks/42", 1280) as page:
        page.evaluate("() => window.MtgPrintPick.open({name: 'Aesi // Aesi', onPick: () => {}})")
        expect(page.locator(".printpick h2")).to_have_text("Printings of “Aesi”")
        page.keyboard.press("Escape")
        page.evaluate("() => window.MtgCardMenu.open({name: 'Aesi // Aesi'}, 300, 300)")
        assert page.locator(".ctxmenu").get_attribute("aria-label") == "Card: Aesi"
        assert page.evaluate("() => MtgCardMenu.shownName('Fire // Ice')") == "Fire // Ice"


def test_a_card_menu_keeps_clear_of_the_side_rail(at: At) -> None:
    with at("/decks/42?view=text", 984, zoom=200) as page:
        page.evaluate(
            "() => { MtgLayers.side = () => 150;"
            " window.MtgCardMenu.open({name: 'Sol Ring', collect: true}, 60, 300); }"
        )
        assert boxes(page, ".ctxmenu")[0]["x"] >= 158


def test_a_deck_message_lies_above_the_card_viewer(at: At) -> None:
    with at("/decks/42?view=text", 1280) as page:
        page.locator("li.row", has_text="Sol Ring").first.click()
        page.locator(".cardview.open").wait_for()
        layers = page.evaluate(
            """() => { const t = document.createElement('div');
              t.className = 'toast deck-toast';
              document.body.append(t);
              const v = document.querySelector('.cardview');
              return [t, v].map(e => Number(getComputedStyle(e).zIndex)); }"""
        )
        assert layers[0] > layers[1]


def test_a_very_long_word_has_its_own_line_in_brewer(at: At) -> None:
    for width, zoom in ((344, 100), (720, 200), (1280, 100)):
        with at("/decks/42?view=brewer", width, zoom=zoom) as page:
            page.locator(".row.brew .name").nth(3).evaluate(
                "e => { e.textContent = 'Abcdefghij'.repeat(3); }"
            )
            settled(page)
            lines = (
                page.locator(".row.brew .name")
                .nth(3)
                .evaluate(
                    "e => { const g = document.createRange(); g.selectNodeContents(e);"
                    " return [g.getClientRects().length, g.getBoundingClientRect().right,"
                    " e.closest('.row').getBoundingClientRect().right]; }"
                )
            )
            assert lines[0] == 1 and lines[1] <= lines[2] + 1, (width, lines)


def test_a_very_long_cost_splits_no_name_in_brewer(at: At) -> None:
    for width, zoom in ((344, 100), (720, 200)):
        with at("/decks/42?view=brewer", width, zoom=zoom) as page:
            split = page.evaluate(
                """() => { document.querySelectorAll('.row.brew .n .mc').forEach(m => {
                    m.innerHTML = `<span class="mana">${'<i class="pip">1</i>'.repeat(10)}</span>`; });
                  return [...document.querySelectorAll('.row.brew .name')].flatMap(e => {
                    const n = e.firstChild, out = [];
                    for (const m of n.data.matchAll(/[A-Za-z]{4,}/g)) { const g = document.createRange();
                      g.setStart(n, m.index); g.setEnd(n, m.index + m[0].length);
                      if (g.getClientRects().length > 1) out.push(m[0]); }
                    return out; }); }"""
            )
            assert split == []


@pytest.mark.parametrize("width", [984, 884, 600, 390])
def test_a_long_cost_stays_in_its_brewer_row(at: At, width: int) -> None:
    with at("/decks/42?view=brewer", width, zoom=200) as page:
        out = page.evaluate(
            """() => { document.querySelectorAll('.row.brew .n .mc').forEach(m => {
                m.innerHTML = `<span class="mana">${'<i class="pip">1</i>'.repeat(10)}</span>`; });
              return [...document.querySelectorAll('.row.brew')].filter(r => {
                const edge = r.getBoundingClientRect().right + 1;
                return [...r.querySelectorAll('.pip')].some(p => p.getBoundingClientRect().right > edge);
              }).length; }"""
        )
        assert out == 0


@pytest.mark.parametrize("width", [600, 640, 720])
def test_no_word_of_the_social_buttons_is_split(at: At, width: int) -> None:
    with at("/decks/42", width, zoom=200) as page:
        lines = page.evaluate(
            """() => { const out = [];
              const w = document.createTreeWalker(document.querySelector('.banner .social'), 4); let n;
              while ((n = w.nextNode())) for (const m of n.data.matchAll(/[A-Za-z]{4,}/g)) {
                const g = document.createRange(); g.setStart(n, m.index); g.setEnd(n, m.index + m[0].length);
                if (g.getClientRects().length > 1) out.push(m[0]); }
              return out; }"""
        )
        assert lines == []
        _even(boxes(page, ".banner .social > .soc"))


def test_the_three_deck_buttons_are_equal_at_double_text(at: At) -> None:
    with at("/decks/42", 884, zoom=200) as page:
        _even(boxes(page, ".banner .controls .primary :is(a.btn, summary.btn, button.btn)"))


def test_the_symbols_of_an_identity_keep_their_ink(at: At) -> None:
    with at("/decks/42", 1280) as page:
        ink = page.evaluate(
            """() => { const line = document.querySelector('.stats .ooi');
              return ['ok', 'bad'].map(k => { line.className = 'ooi ' + k;
                line.insertAdjacentHTML('beforeend', '<i class="pip G"><svg></svg></i>');
                return getComputedStyle(line.lastElementChild.firstChild).color
                  === getComputedStyle(line.lastElementChild).color; }); }"""
        )
        assert ink == [True, True]


@pytest.mark.parametrize("width", [600, 620, 640, 660])
def test_the_buttons_of_a_watched_printing_keep_their_order(at: At, width: int) -> None:
    with at("/decks/42", width) as page:
        _printings(page)
        page.locator(".pptile").first.click()
        settled(page)
        order = "() => [...document.querySelectorAll('.ppacts > *')].filter(e => e.offsetWidth)"
        page.locator(".ppwatch").click()
        expect(page.locator(".ppwatched")).to_be_visible()
        settled(page)
        assert not page.evaluate(order + ".some(e => e.classList.contains('btn-row'))")
        found = boxes(page, ".ppacts > *")
        _even(found)
        use = boxes(page, ".ppuse")[0]
        assert all(
            b["r"] <= use["x"] if abs(b["y"] - use["y"]) < 4 else b["y"] > use["y"]
            for b in boxes(page, ".ppacts > :not(.ppuse)")
        )


def test_one_format_stands_beside_its_label_on_a_phone(at: At) -> None:
    with at("/decks/42", 390, zoom=200) as page:
        page.evaluate("() => window.MtgCardView.open({name: 'Sol Ring', text: 'x', legal: 'commander'})")
        page.locator(".cardview.open .legal .chips > *").first.wait_for()
        value, label = boxes(page, ".cardview dd.legal")[0], boxes(page, ".cardview dt")
        assert any(value["x"] >= t["r"] and abs(value["y"] - t["y"]) < 20 for t in label), (value, label)


def test_a_failed_load_offers_no_filter_and_says_no_false_none(at: At) -> None:
    with at("/decks/42", 1280) as page:
        page.route("**/scan/api/**", lambda r: r.abort())
        page.evaluate("() => window.MtgPrintPick.open({name: 'Sol Ring', onPick: () => {}})")
        page.locator(".ppstatus.error").wait_for()
        settled(page)
        assert not boxes(page, ".printpick .pptools") and not boxes(page, ".printpick .ppcount .sizeseg")
        page.evaluate("() => document.querySelectorAll('.printpick .pptools button').forEach(b => b.click())")
        frame(page)
        expect(page.locator(".ppstatus")).to_contain_text("Printings could not be loaded.")
        expect(page.locator(".ppstatus button")).to_have_text("Try again")
        page.unroute("**/scan/api/**")
        page.locator(".ppstatus button").click()
        page.locator(".pptile").first.wait_for()
        assert boxes(page, ".printpick .pptools")


def test_a_typed_deck_closes_the_pasted_list(at: At) -> None:
    with at("/decks/42/compare?with=50", 1280) as page:
        other, fold = page.locator("#cmp-with"), page.locator(".cmp-form details.fold")
        fold.locator("summary").click()
        fold.locator("textarea").fill("1 Sol Ring")
        other.fill("50")
        expect(fold).not_to_have_attribute("open", "")
        with page.expect_navigation():
            other.press("Enter")
        assert "with=50" in page.url and "Sol" not in page.url


@pytest.mark.parametrize("width", [390, 344])
def test_the_question_before_a_comment_holds_its_buttons_at_double_text(at: At, width: int) -> None:
    with at("/decks/42", width, zoom=200) as page:
        page.locator("#ctext").fill("Nice deck")
        page.locator(".newcomment button[type=submit]").click()
        both = boxes(page, ".newcomment > .confirmbar button")
        said = page.locator(".newcomment > .confirmbar button").all_inner_texts()
        post, cancel = both if "Post" in said[0] else both[::-1]
        bar = boxes(page, ".newcomment > .confirmbar")[0]
        assert max(cancel["r"], post["r"]) <= bar["r"] and min(cancel["x"], post["x"]) >= bar["x"]
        assert abs((cancel["r"] - cancel["x"]) - (post["r"] - post["x"])) <= 1
        assert post["y"] < cancel["y"] or post["x"] > cancel["r"]
        page.locator(".newcomment > .confirmbar button", has_text="Post").click()
        expect(page.locator(".newcomment > .confirmbar")).to_have_count(0)
        expect(page.locator(".newcomment button[type=submit]")).to_be_focused()


def test_the_question_before_a_comment_has_its_main_button_last(at: At) -> None:
    with at("/decks/42", 1280) as page:
        page.locator("#ctext").fill("Nice deck")
        page.locator(".newcomment button[type=submit]").click()
        both = boxes(page, ".newcomment > .confirmbar button")
        said = page.locator(".newcomment > .confirmbar button").all_inner_texts()
        post, cancel = both if "Post" in said[0] else both[::-1]
        assert abs(cancel["y"] - post["y"]) < 2 and cancel["r"] < post["x"]
        assert abs((cancel["r"] - cancel["x"]) - (post["r"] - post["x"])) <= 1
        assert post["r"] > boxes(page, ".newcomment > .confirmbar")[0]["r"] - 20
        assert not boxes(page, ".newcomment button[type=submit]")
        page.locator(".newcomment > .confirmbar button", has_text="Cancel").click()
        assert boxes(page, ".newcomment button[type=submit]")


SEEN = """() => [...document.querySelectorAll('.pppreview .ppprices dd')].map(e => {
  const r = e.getBoundingClientRect();
  return [r.top + 3, r.bottom - 3].every(y => {
    const hit = document.elementFromPoint(r.left + r.width / 2, y);
    return !!hit && (hit === e || e.contains(hit));
  });
})"""


@pytest.mark.parametrize(
    ("width", "height", "zoom", "least"),
    [
        (1024, 900, 200, 1),
        (1280, 1000, 100, 3),
        (1280, 1041, 100, 3),
        (1280, 1089, 100, 3),
        (1280, 1091, 100, 3),
        (1280, 1200, 100, 3),
    ],
)
def test_watching_a_printing_keeps_its_prices_in_view(
    at: At, width: int, height: int, zoom: int, least: int
) -> None:
    with at("/decks/42", width, height=height, zoom=zoom) as page:
        _printings(page)
        page.locator(".pptile", has_text="Etched").first.click()
        page.locator(".ppwatch").click()
        expect(page.locator(".ppwatched")).to_be_visible()
        settled(page)
        seen = page.evaluate(SEEN)
        assert len(seen) == 3 and all(seen[:least]), seen
        assert page.locator(".ppacts :focus").count() == 1
        low = [b for b in boxes(page, ".ppacts > *") if b["b"] - b["y"] < 44]
        assert low == []
