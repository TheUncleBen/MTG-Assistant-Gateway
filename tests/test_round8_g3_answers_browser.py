from __future__ import annotations

import pytest

from .round8_g3_measure import READ, box_of, faults, page_at, served

pytest.importorskip("playwright")
DECK = "/decks/42?view={}"


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    with served(tmp_path_factory.mktemp("answers")) as s:
        yield s


def _compared(page) -> None:
    page.evaluate(
        """() => { document.querySelector(".cmp-form details").open = true;
        document.querySelector(".cmp-form textarea").value = "15 Forest\\n15 Island\\n1 Sol Ring"; }"""
    )
    with page.expect_navigation():
        page.locator(".cmp-form button").last.click()


def test_one_long_list_of_a_comparison_runs_in_two_columns(site):
    js = """
    const r = all(".cmp-long .tr").map(box), left = new Set(r.map((x) => Math.round(x.l)));
    ask(r.length > 20, "rows", r.length);
    const two = innerWidth >= 800;
    ask(left.size === (two ? 2 : 1), "columns", left.size);
    if (two) {
      const top = Math.min(...r.map((x) => x.t)), heads = r.filter((x) => near(x.t, top, 0.6));
      ask(heads.length === 2, "columns that start at one height", heads.length);
      ask(r.length * r[0].h > 1.8 * (Math.max(...r.map((x) => x.b)) - top), "height against one column");
    }
    """
    sizes = [(360, 100), (800, 100), (1280, 100), (1280, 200)]
    assert faults(site, "/decks/42/compare", sizes, js, before=_compared) == []


def test_table_view_keeps_one_line_a_card_while_it_fits(site):
    js = """
    const t = one(".deckview .th").getClientRects().length;
    ask(t === 1, "head of the table", t);
    const r = row("Acidic Slime"), n = line(one(".name", r)), y = line(one(".ty", r));
    ask(Math.abs(n.y - y.y) < n.h / 2, "type beside the name", n.y, y.y);
    ask(document.documentElement.scrollWidth <= innerWidth, "page width");
    """
    assert faults(site, DECK.format("table"), [(1280, 100), (1280, 200), (1920, 200)], js) == []


def test_a_cost_stands_beside_the_name_while_the_longest_word_fits(site):
    js = """
    for (const t of all(".deckview .c > .ph .t")) {
      const n = one(".nm", t), m = one(".mana", t);
      if (!m || t.matches(".wide-word")) continue;
      const k = box(t).w / t.offsetWidth, r = words(n), w = [];
      for (const part of n.textContent.matchAll(/[^\\s-]+-?/g)) {
        r.setStart(n.firstChild, part.index); r.setEnd(n.firstChild, part.index + part[0].length);
        w.push(Math.max(...[...r.getClientRects()].map((x) => x.width)));
      }
      const fits = Math.max(...w) + box(m).w + 0.3 * 14 * k < box(t).w - 2;
      if (fits) ask(box(m).l > line(n).l + 20, "cost under " + n.textContent, box(m).l, line(n).l);
    }
    """
    assert faults(site, DECK.format("grid"), [(360, 100), (720, 100), (1280, 100)], js) == []
    assert faults(site, DECK.format("scroll"), [(360, 100), (720, 100)], js) == []


def test_the_foil_mark_has_a_white_ring_on_a_card_without_a_picture(site):
    js = """
    const s = getComputedStyle(one(".deckview .c > .finish")).boxShadow;
    ask(/rgb\\(255, 255, 255\\) 0px 0px 0px 1px/.test(s), "ring of the mark: " + s);
    """
    assert faults(site, DECK.format("grid"), [(360, 100), (1280, 100)], js) == []


def test_the_fields_over_the_deck_fill_their_lines(site):
    js = """
    const v = one(".toolbar .views"), w = box(v), f = all(".field", v).map(box), rows = new Map();
    for (const x of f) { const k = Math.round(x.b / 12); rows.set(k, [...(rows.get(k) || []), x]); }
    const s = (n) => box(one(`.field:has([name=${n}])`, v));
    for (const r of rows.values()) {
      r.sort((a, b) => a.l - b.l);
      ask(near(r[0].l, w.l) && near(r[r.length - 1].r, w.r, 2), "ends of a line", r[0].l, r[r.length - 1].r);
      r.slice(1).forEach((x, i) => ask(x.l - r[i].r < 30, "room between two fields", x.l - r[i].r));
    }
    ask(near(s("view").y, s("group").y), "View as beside Group by", s("view").y, s("group").y);
    const words2 = [...document.querySelectorAll(".toolbar .views select")];
    for (const x of words2) ask(x.scrollWidth <= x.clientWidth + 1, "value cut");
    """
    sizes = [(720, 100), (884, 100), (720, 200), (800, 200), (884, 200), (984, 200), (1280, 200)]
    for view in ("grid", "text"):
        assert faults(site, DECK.format(view), sizes, js) == []


def test_the_box_to_add_cards_has_one_arrangement_from_800_to_984(site):
    js = """
    const i = box(one(".toolbar .quickrow input"));
    const b = all(".toolbar .quickrow > :is(.btn, button)");
    ask(b.length === 2, "buttons", b.length);
    const [x, y] = b.map(box);
    ask(x.t > i.b && near(x.t, y.t), "two buttons under the field", i.b, x.t, y.t);
    """
    assert faults(site, DECK.format("text"), [(800, 200), (834, 200), (884, 200), (984, 200)], js) == []


def test_add_category_is_one_bar_under_all_columns(site):
    js = """
    const v = box(one(".deckview")), a = box(one(".deckview .addcat"));
    ask(near(a.l, v.l, 2) && near(a.r, v.r, 2), "edges of the bar", a.l, a.r, v.l, v.r);
    ask(a.t >= Math.max(...all(".deckview .stack").map((x) => box(x).b)) - 1, "under every column", a.t);
    """
    for view in ("text", "brewer"):
        assert faults(site, DECK.format(view), [(360, 100), (1280, 100), (1920, 100), (1280, 200)], js) == []


def test_brewer_fills_its_columns_and_starts_the_count_at_the_edge(site):
    js = """
    const r = all(".deckview .row"), by = new Map();
    for (const x of r) { const b = [...x.getClientRects()]; ask(b.length === 1, "parts of a card", b.length);
      const k = Math.round(b[0].left / 20); by.set(k, Math.max(by.get(k) || 0, b[0].bottom)); }
    const ends = [...by.values()], top = box(one(".deckview")).t;
    ask(Math.min(...ends) - top > 0.6 * (Math.max(...ends) - top), "shortest column", ...ends);
    for (const h of all(".deckview .stackhead")) {
      const n = one(".row", h.parentElement);
      if (n) ask(near(box(h).l, box(n).l, 20), "heading over its first card", box(h).l, box(n).l);
    }
    const x = row("Acidic Slime");
    ask(near(line(one(".q", x)).l, line(one(".ty", x)).l, 2), "count at the edge of the type",
      line(one(".q", x)).l, line(one(".ty", x)).l);
    """
    assert faults(site, DECK.format("brewer"), [(1280, 100), (1920, 100), (1920, 200)], js) == []


def test_not_in_deck_stands_beside_the_count_where_it_fits(site):
    js = """
    const t = one(".stackhead .outtag"), m = t.previousElementSibling;
    ask(near(box(t).y, line(m).y, 3), "beside the count", box(t).y, line(m).y);
    """
    sizes = [(360, 100), (600, 200), (673, 200), (720, 200), (1280, 200)]
    assert faults(site, DECK.format("grid"), sizes, js) == []


def test_a_row_of_cards_shows_that_it_goes_on(site):
    js = """
    const c = all(".deckview.scroll .cards").find((x) => x.scrollWidth > x.clientWidth + 20), e = box(c);
    const cut = all(".c", c).map(box).find((x) => x.r > e.r + 1 && x.l < e.r);
    ask(!!cut && e.r - cut.l >= 20, "part of the next card", cut ? e.r - cut.l : 0);
    """
    assert faults(site, DECK.format("scroll"), [(360, 100), (360, 200)], js) == []


def test_goldfish_buttons_and_size_switch_at_large_text(site):
    js = """
    const b = all(".gf-solo .btn, .gf-solo button").find((x) => /Card models/.test(x.textContent));
    const y = [...words(b).getClientRects()].filter((x) => x.width > 2).map((x) => x.top);
    ask(Math.max(...y) - Math.min(...y) < 14, "lines of Card models", ...y);
    const s = one(".gf-size"), c = box(one(".gf-controls"));
    const l = box(one(".lbl", s)), g = box(one(".sizeseg", s));
    const alone = all(".gf-controls > button").every((x) => box(x).b < g.t || box(x).t > g.b);
    if (alone) ask(near(l.l, c.l, 12) && near(g.r, c.r, 12), "ends of the line", l.l, g.r, c.l, c.r);
    """
    assert faults(site, "/decks/42/goldfish", [(360, 200), (768, 200), (884, 200), (1280, 200)], js) == []


def test_export_tabs_stand_in_even_halves_and_the_words_over_the_list(site):
    js = """
    const t = all("#export [role=tab]"), w = t.map((x) => box(x).w);
    for (const x of t) ask(x.scrollWidth <= x.clientWidth + 1, "words past their tab");
    if (new Set(t.map((x) => Math.round(box(x).t))).size > 1)
      ask(Math.max(...w) - Math.min(...w) < 2, "widths of the tabs", ...w);
    const p = one("#export .xpane:not([hidden]) .xlost"), a = one("#export textarea");
    ask(!!p && box(p).b <= box(a).t, "words over the list");
    """
    assert (
        faults(
            site, "/decks/42", [(360, 200), (360, 100), (1280, 100)], js, before=box_of("export"), height=780
        )
        == []
    )


def test_the_viewer_of_a_laptop_at_large_text_opens_with_its_button_in_view(site):
    with page_at(site, "/cards?q=s", 1280, 200, height=800) as page:
        page.locator(".cardgrid .pic").first.click()
        page.locator(".cardview.open .acts .btn-primary").wait_for()
        found = page.evaluate(
            "async () => {"
            + READ
            + """
            await drawn();
            const i = box(one(".cardview .info")), b = box(one(".cardview .acts .btn-primary"));
            ask(b.b <= i.b, "Add to deck in view", b.b, i.b);
            return bad; }"""
        )
        assert found == []


def test_a_long_group_of_the_odds_takes_five_lines_at_most(site):
    js = """
    const c = all(".oddstable td").find((x) => /Card draw and card/.test(x.textContent));
    const n = new Set([...words(c).getClientRects()].map((x) => Math.round(x.top))).size;
    ask(n <= 5, "lines", n);
    """
    assert faults(site, "/decks/50", [(360, 200)], js) == []


def test_intended_formats_use_the_free_height_of_the_window(site):
    js = """
    one("#newpkg .pickm-btn").click();
    await drawn();
    await drawn();
    const l = box(one("#newpkg .pickm-pop")), p = box(one("#newpkg"));
    ask(l.b - l.t > 380, "height of the list", l.t, l.b);
    ask(p.t >= 0 && p.b <= innerHeight, "box in the window", p.t, p.b);
    """
    assert faults(site, "/decks", [(1920, 100)], js, before=box_of("newpkg"), height=1080) == []


def test_three_export_tabs_never_stand_two_and_one(site):
    js = """
    const t = all("#export [role=tab]"), rows = {};
    for (const x of t) rows[Math.round(box(x).t)] = (rows[Math.round(box(x).t)] || 0) + 1;
    ask(t.length === 3, "tabs", t.length);
    ask(new Set(Object.values(rows)).size === 1, "tabs in each row", ...Object.values(rows));
    """
    assert faults(site, "/decks/46", [(320, 200), (360, 200), (360, 100)], js, before=box_of("export")) == []
