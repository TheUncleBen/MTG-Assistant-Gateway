from __future__ import annotations

import pytest

from .round8_g3_measure import FOLDS, PHONES, WIDE, faults, served

pytest.importorskip("playwright")
BIG = [(w, 200) for w in (*PHONES, *FOLDS, *WIDE)]
PLAIN = [(w, 100) for w in (*PHONES, *FOLDS, *WIDE)]


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    with served(tmp_path_factory.mktemp("deckpage")) as s:
        yield s


def test_curve_bars_are_as_long_as_their_numbers_say_and_stand_over_their_labels(site):
    js = """
    const bars = all(".curve .bar").map((b) => [Number(one("b", b).textContent), box(one(".col", b)),
      box(b)]);
    const labels = all(".curveaxis .mv").map((m) => box(m).x);
    const side = bars[2][1].h < 30;
    const most = bars.reduce((a, b) => (b[0] > a[0] ? b : a));
    for (const [n, c, b] of bars) {
      if (n < 3) continue;
      const long = side ? c.w : c.h, top = side ? most[1].w : most[1].h;
      ask(near(long / top, n / most[0], 0.03), "length of " + n, long, top);
    }
    if (!side) bars.forEach(([n, c, b], i) => ask(near(b.x, labels[i], 1.5), "label under bar " + i, b.x,
      labels[i]));
    """
    assert faults(site, "/decks/42", PLAIN + [(360, 200), (412, 200), (1280, 200)], js) == []


def test_banner_buttons_share_a_row_at_one_width(site):
    js = """
    const b = all(".banner .controls .primary > *").map(box);
    for (const a of b) for (const c of b) if (near(a.t, c.t, 2)) ask(near(a.w, c.w, 1.5), "width", a.w, c.w);
    """
    assert faults(site, "/decks/42", PLAIN + BIG, js) == []
    assert faults(site, "/decks/47", PLAIN, js) == []


def test_banner_stands_in_the_page_column_on_phones(site):
    js = """
    const t = box(one(".banner h1")).l, under = all(".toolbar")[0], b = box(one(".banner"));
    const left = box(under).l;
    ask(near(t, left, 1), "left edge of the title", t, left);
    const next = [...one(".banner").parentElement.children].filter((e) => e.getClientRects().length &&
      box(e).t >= b.b - 1)
      .map((e) => box(e).t).sort((x, y) => x - y)[0];
    ask(near(next - b.b, 14, 1.5), "gap under the banner", next - b.b);
    """
    assert faults(site, "/decks/42", [(w, 100) for w in PHONES], js) == []


def test_not_in_deck_stands_in_the_middle_of_its_tag_with_even_gaps(site):
    js = """
    const tag = one(".stackhead .outtag"), head = tag.closest(".stackhead"), t = line(tag), b = box(tag);
    ask(near(t.y, b.y, 1.5), "words in the tag", t.y, b.y);
    const meta = line(one(".meta", head), false), list = box(head.nextElementSibling);
    if (meta.t < b.b && b.t < meta.b) ask(near(meta.y, b.y, 2), "count on the line of the tag", meta.y, b.y);
    else ask(near(b.t - meta.b, list.t - b.b, 3 * em(document.documentElement) / 14),
      "room over and under the tag", b.t - meta.b, list.t - b.b);
    """
    assert (
        faults(
            site, "/decks/42?view=brewer", [(360, 100), (1280, 100), (360, 200), (984, 200), (1280, 200)], js
        )
        == []
    )


def test_deck_checks_start_in_line_and_the_mark_stands_on_its_line(site):
    js = """
    const rows = all(".checks li"), names = rows.map((r) => line(one("b", r)));
    names.forEach((n) => ask(near(n.l, names[0].l, 0.6), "start of the label", n.l, names[0].l));
    for (const r of rows) {
      const s = one("svg.i", r);
      if (s) ask(near(box(s).y, line(one("b", r)).y, 1.6), "mark beside its words", box(s).y, line(one("b",
        r)).y);
    }
    const values = rows.map((r) => line(one(":scope > span", r)));
    if (innerWidth < 660 && em(document.documentElement) > 20)
      values.forEach((v) => ask(near(v.l, names[0].l, 1.5), "start of the value", v.l, names[0].l));
    """
    assert faults(site, "/decks/42", [*PLAIN, (360, 200), (412, 200), (600, 200), (1280, 200)], js) == []


MARKS = """
for (const name of ["Aesi", "Sol Ring", "Acidic Slime", "Forest"]) {
  const r = row(name), n = one(".name", r), end = line(n, true);
  let at = end.r;
  for (const [i, m] of all(".owned, .finish", r).entries()) {
    const b = box(m), over = near(b.y, end.y, end.h * 0.45);
    ask(!over || b.l - at < em(n), name + " " + m.className + " away from the name", b.l - at);
    ask(over || b.t < end.b + end.h * 1.2 && near(b.l, line(n).l, em(n) * (i ? 2.5 : 1)),
      name + " " + m.className + " on another line", b.t, end.b);
    if (over) at = b.r;
  }
}
"""


@pytest.mark.parametrize("view", ["text", "table", "brewer"])
def test_dot_and_foil_mark_follow_the_last_word_of_the_name(site, view):
    assert faults(site, f"/decks/42?view={view}", PLAIN + BIG, MARKS) == []


def test_dot_of_a_short_name_stays_on_the_line_of_the_name(site):
    js = """
    for (const name of ["Sol Ring", "Forest"]) {
      const r = row(name), n = line(one(".name", r)), d = box(one(".owned", r));
      ask(near(d.y, n.y, n.h * 0.45), name, d.y, n.y);
    }
    """
    for view in ("table", "brewer", "text"):
        assert faults(site, f"/decks/42?view={view}", [(360, 200), (412, 200), (884, 200)], js) == []


def test_at_600_the_page_is_in_its_wide_form(site):
    js = """
    const add = box(one(".toolbar")),
      b = all(".toolbar .controls button, .addbar button, .seltools button, .toolbar button")
      .filter((x) => /More ways to add|Select cards/.test(x.textContent)).map(box);
    ask(b.length > 0, "buttons", b.length);
    b.forEach((x) => ask(x.w < add.w * 0.6, "button fills the row", x.w, add.w));
    """
    assert faults(site, "/decks/42", [(600, 100), (601, 100)], js) == []
    guide = """
    ask(all(".gf-guide li, .gf-steps li").length >= 6, "steps in view",
      all(".gf-guide li, .gf-steps li").length);
    """
    assert faults(site, "/decks/42/goldfish", [(600, 100), (673, 100)], guide) == []


def test_text_view_lands_are_no_taller_than_other_rows_and_stand_in_the_middle(site):
    js = """
    const land = row("Evolving Wilds"), b = box(land), n = line(one(".name", land));
    ask(b.h <= box(row("Sol Ring")).h + 0.6, "height", b.h, box(row("Sol Ring")).h);
    ask(near(n.y, b.y, 2), "words in the row", n.y, b.y);
    """
    assert faults(site, "/decks/42?view=text", [(360, 100)], js) == []


def test_text_view_keeps_cost_set_and_price_on_one_line_at_large_text(site):
    js = """
    for (const name of ["Sol Ring", "Aesi", "Rampant Growth"]) {
      const r = row(name), c = box(one(".mc .pip", r)), s = line(one(".set", r)), p = line(one(".price", r));
      ask(near(c.y, s.y, s.h / 2) && near(s.y, p.y, s.h / 2), name, c.y, s.y, p.y);
      ask(near(p.r, box(r).r, 8), name + " price at the right", p.r, box(r).r);
    }
    """
    assert faults(site, "/decks/42?view=text", [(360, 200), (412, 200)], js) == []


def test_color_identity_keeps_room_before_its_symbols(site):
    js = """
    const p = one(".ooi"), m = one(".mana", p), s = m.previousSibling, r = document.createRange();
    r.setStart(s, s.data.trimEnd().length - 1); r.setEnd(s, s.data.trimEnd().length);
    const a = r.getBoundingClientRect(), q = box(m);
    if (near(a.top, q.t, 12)) ask(box(one(".pip", m)).l - a.right >= 5, "gap", box(one(".pip",
      m)).l - a.right);
    """
    assert faults(site, "/decks/42", [(412, 100), (1280, 100)], js, themes=("light", "dark")) == []


def test_brewer_costs_end_at_one_edge_on_one_line(site):
    js = """
    const ends = [];
    for (const r of all(".row.brew")) {
      const p = all(".mc .pip", r);
      if (!p.length) continue;
      ends.push(box(r).r - box(p[p.length - 1]).r);
      if (p.length < 5) ask(near(box(p[0]).t, box(p[p.length - 1]).t, 2),
        r.dataset.card + " cost over two lines", p.length);
    }
    ask(Math.max(...ends) - Math.min(...ends) < 3, "right edges", Math.min(...ends), Math.max(...ends));
    """
    assert faults(site, "/decks/42?view=brewer", PLAIN + BIG, js) == []


def test_brewer_cost_stands_beside_the_name_where_it_fits_and_lands_keep_no_empty_line(site):
    js = """
    const r = row("Aesi"), n = line(one(".name", r), true), c = box(one(".mc", r));
    const marks = all(".nl > :not(.name)", r).map((x) => box(x).r);
    const room = box(one(".bd > .n", r)).r - Math.max(n.r, ...marks);
    if (room > c.w + 8) ask(near(n.y, c.y, n.h / 2), "cost beside the name", n.y, c.y);
    const gaps = ["Command Tower", "Evolving Wilds", "Coral Atoll", "Island", "Forest"].map((x) => {
      const q = row(x);
      return line(one(".ty", q)).t - line(one(".name", q), true).b;
    });
    ask(Math.max(...gaps) - Math.min(...gaps) < 2.5, "room under land names", ...gaps);
    """
    assert faults(site, "/decks/42?view=brewer", [(w, 200) for w in (360, 412, 600, 720, 984)], js) == []


def test_frame_of_a_card_without_a_picture_keeps_its_corners(site):
    js = """
    const c = one(".deckview .c:has(> .ph)"), p = one(".ph", c);
    const outer = parseFloat(getComputedStyle(c).borderTopLeftRadius),
      inner = getComputedStyle(p).borderTopLeftRadius;
    ask(inner !== "0px", "corner of the fill", parseFloat(inner), outer);
    """
    for view in ("grid", "scroll", "stacks"):
        assert faults(site, f"/decks/42?view={view}", [(412, 100), (1280, 100)], js) == []


def test_odds_sentence_stands_level_with_its_fields(site):
    js = """
    const say = one(".odds .oddsform .say"), by = line(one(".odds .oddsform .by label"));
    const walk = document.createTreeWalker(say, NodeFilter.SHOW_TEXT), plain = [];
    for (let t = walk.nextNode(); t; t = walk.nextNode())
      if (/card of each|^\\s*cards\\s*$/.test(t.data)) { const r = document.createRange();
        r.selectNodeContents(t); plain.push(r.getBoundingClientRect()); }
    ask(plain.length > 0, "words", plain.length);
    const field = box(one("input", say));
    for (const p of plain) { const y = (p.top + p.bottom) / 2; if (near(y, field.y, 15)) ask(near(y,
      field.y, 1), "words beside the field", y, field.y); }
    """
    assert faults(site, "/decks/42", [(600, 100), (720, 100), (984, 100), (1280, 100)], js) == []


def test_odds_fields_share_a_width_and_rows_take_one_line_at_large_text(site):
    js = """
    if (innerWidth > 400) {
      const by = all(".odds .by .msel-btn, .odds .by select:not(.msel-native)")[0];
      const say = all(".odds .say .msel-btn, .odds .say select:not(.msel-native)")[0];
      ask(near(box(by).w, box(say).w, 2), "width of the two fields", box(by).w, box(say).w);
    }
    for (const r of all(".oddstable tbody tr, .oddstable tr").filter((x) => x.querySelector("td"))) {
      const c = all("td", r).map((d) => line(d));
      ask(near(c[0].y, c[1].y, 3) && near(c[1].y, c[2].y, 3), r.textContent, c[0].y, c[1].y, c[2].y);
    }
    """
    assert faults(site, "/decks/42", [(360, 200), (412, 200), (600, 200)], js) == []


def test_odds_group_of_two_lines_keeps_room_to_its_lines(site):
    js = """
    const d = all(".oddstable td:first-child").map((x) => [x, line(x), line(x,
      true)]).filter((x) => x[2].b - x[1].b > 5);
    ask(d.length > 0, "groups of two lines", d.length);
    for (const [x, a, z] of d) ask(a.t - box(x).t >= 4 && box(x).b - z.b >= 4, x.textContent.slice(0, 20),
      a.t - box(x).t, box(x).b - z.b);
    """
    assert faults(site, "/decks/50", [(360, 100), (360, 200), (600, 200)], js) == []


def test_quantity_numbers_keep_the_inset_of_the_names(site):
    js = """
    const t = one(".stats .side table.qty"), b = box(t);
    for (const r of all("tr", t).filter((x) => x.querySelector("td"))) {
      const c = all("td", r), e = one("button", c[0]) || c[0], n = line(e), q = line(c[c.length - 1]);
      ask(near(n.l - b.l, b.r - q.r, 1.5), r.textContent.trim(), n.l - b.l, b.r - q.r);
      ask(innerWidth !== 360 || q.h > 25 || near(box(r).h, 45, 1), "height of a row", box(r).h);
    }
    """
    assert faults(site, "/decks/42", [(360, 100), (360, 200), (412, 200), (600, 200), (673, 200)], js) == []


def test_scroll_view_starts_at_the_edge_of_its_heading_and_keeps_costs_beside_names(site):
    js = """
    const s = all(".deckview .stack")[1], c = all(".c", s)[0], h = one(".stackhead", s);
    ask(near(box(c).l, box(h).l, 0.3), "left edge", box(c).l, box(h).l);
    for (const list of all(".deckview .cards")) {
      const names = all(".c > .ph .t", list).filter((t) => t.querySelector(".pip"));
      const under = names.map((t) => box(one(".mana", t)).t > line(one(".nm", t), true).b - 4);
      ask(new Set(under).size < 2, "costs at two places", under.filter(Boolean).length, under.length);
    }
    """
    sizes = [(360, 100), (600, 100), (673, 100), (720, 100)]
    assert faults(site, "/decks/42?view=scroll", sizes, js) == []


def test_table_columns_stand_at_one_place_in_every_category(site):
    js = """
    const at = {};
    for (const r of all(".deckview.table .th")) for (const k of ["ty", "mv", "mc", "set", "price"]) {
      const c = one("." + k, r); if (c) (at[k] = at[k] || []).push(box(c).l);
    }
    for (const k in at) ask(Math.max(...at[k]) - Math.min(...at[k]) < 1.5, k, Math.min(...at[k]),
      Math.max(...at[k]));
    const head = one(".deckview.table .th"), sizes = [...head.children].map(em);
    ask(Math.max(...sizes) - Math.min(...sizes) < 0.1, "size of the headings", ...sizes);
    for (const r of all(".deckview.table .row")) {
      const p = all(".mc .pip", r), s = one(".set", r);
      if (p.length && near(box(p[0]).y, line(s).y, 8)) ask(line(s).l - box(p[p.length - 1]).r >= 4,
        r.dataset.card, line(s).l, box(p[p.length - 1]).r);
    }
    """
    assert faults(site, "/decks/42?view=table", [(884, 100), (984, 100), (1280, 100)], js) == []


def test_table_at_large_text_keeps_no_empty_line_and_one_place_for_each_value(site):
    js = """
    const land = row("Evolving Wilds"), spell = row("Sol Ring"), ring = all('.row[data-card="Sol Ring"]');
    const gap = line(one(".ty", land)).t - line(one(".name", land), true).b;
    ask(gap < 14, "empty line in a land", gap);
    const ends = all(".deckview.table .row").map((r) => line(one(".mv", r)).r);
    ask(Math.max(...ends) - Math.min(...ends) < 2, "right edge of the mana value", Math.min(...ends),
      Math.max(...ends));
    const s = line(one(".set", spell)), p = line(one(".price", spell));
    if (innerWidth === 360) ask(near(s.y, p.y, 4), "price beside the set", s.y, p.y);
    """
    assert faults(site, "/decks/42?view=table", [(360, 200), (412, 200), (600, 200), (720, 200)], js) == []


def test_headings_start_at_one_height_and_keep_one_distance(site):
    js = """
    const h = all(".stackhead").filter((x) => !one("h2", x).classList.contains("wide-word")).map((x) => {
      const t = one(".title", x), m = one(".meta", x);
      return [line(t).t - box(x).t, line(m).t - line(t, true).b, t.textContent];
    });
    const a = h.map((x) => x[0]), b = h.map((x) => x[1]);
    ask(Math.max(...a) - Math.min(...a) < 1.6, "first line", ...a);
    ask(Math.max(...b) - Math.min(...b) < 1.6, "line under the name", ...b);
    """
    assert faults(site, "/decks/50?view=text", [(884, 100), (1280, 100)], js) == []
    assert faults(site, "/decks/50?view=stacks", [(360, 100), (720, 100), (1280, 100)], js) == []


def test_stack_heading_keeps_its_menu_dots_beside_a_short_name(site):
    js = """
    for (const h of all(".stackhead")) {
      const t = one(".title", h), k = one(".kebab", h);
      if (!/^(Creature|Artifact|Land)$/.test(t.textContent)) continue;
      ask(near(box(k).y, line(t).y, 25) && box(k).w >= 44, t.textContent, box(k).y, line(t).y, box(k).w);
    }
    """
    assert faults(site, "/decks/42?view=stacks", [(600, 200), (834, 200), (1280, 200)], js) == []


def test_other_members_deck_social_row_view_button_and_gaps(site):
    js = """
    const s = all(".banner .social .soc").filter((x) => x.dataset.social !== "follow").map(box);
    s.forEach((b) => ask(near(b.t, s[0].t, 2), "one row", b.t, s[0].t));
    const p = box(one(".banner .controls .primary")),
      g = s[0].t - Math.max(...all(".banner .controls .primary > *").map((e) => box(e).b));
    ask(near(g, 7, 1.6), "gap between the button rows", g);
    """
    assert faults(site, "/decks/47", [(673, 100), (720, 100), (800, 100), (834, 100), (1280, 100)], js) == []
    view = """
    const b = one(".toolbar .viewbtn"), t = one(".toolbar");
    ask(box(t).r - box(b).r < 20, "room at the right of View", box(t).r - box(b).r);
    """
    assert faults(site, "/decks/47", [(360, 100), (412, 100)], view) == []


def test_goldfish_buttons_share_a_width_and_the_main_one_is_last(site):
    js = """
    const b = all(".gf-controls > button"), main = b.find((x) => x.classList.contains("btn-primary"));
    for (const x of b) if (near(box(x).t, box(main).t, 2)) {
      ask(near(box(x).w, box(main).w, 1.5), x.textContent + " width", box(x).w, box(main).w);
      ask(box(x).l <= box(main).l, x.textContent + " right of the main one", box(x).l, box(main).l);
    }
    const size = one(".gf-size"), label = line(one(".lbl", size)), seg = box(one(".sizeseg", size));
    ask(seg.l - label.r < 20, "label beside its switch", seg.l - label.r);
    """
    assert faults(site, "/decks/42/goldfish", [(w, 100) for w in (*FOLDS, 834, 940, *WIDE, 1920)], js) == []


def test_compare_rows_and_panels(site):
    js = """
    const r = all(".cmp-t .tr").filter((x) => !x.textContent.includes("→") &&
      x.querySelector(".cardlink"))[0];
    ask(line(one(".q", r)).b > line(one(".nm", r)).t && box(one(".cardlink", r)).l > line(one(".q", r)).r,
      "count beside the name",
        line(one(".q", r)).b, line(one(".nm", r)).t);
    """
    assert faults(site, "/decks/42/compare?with=50", [(360, 200), (412, 200), (600, 200)], js) == []
    panels = """
    const t = all(".cmp-st2 > *").map(box);
    if (t.length > 1 && t[1].t > t[0].b - 2) ask(t[1].t - t[0].b < 16, "gap between the statistics panels",
      t[1].t - t[0].b);
    """
    assert (
        faults(site, "/decks/42/compare?with=50", [(360, 100), (412, 100), (600, 100), (720, 100)], panels)
        == []
    )


def test_deck_list_uses_the_room_beside_its_picture(site):
    js = """
    const d = all("ul.decklist.list .deck");
    for (const x of d) {
      const p = box(one(".thumb", x)), n = line(one(".name", x)), k = box(one(".kebab", x));
      const beside = n.t < p.b && n.l > p.r || near(k.y, p.y, 14);
      ask(beside, one(".name", x).textContent.slice(0, 12), p.b, n.t, k.y);
      for (const t of all(".pill", x)) ask(box(t).r <= box(one("a", x)).r - 8, "tag inside the row",
        box(t).r, box(one("a", x)).r);
    }
    """
    assert faults(site, "/decks?view=list", [(360, 200), (412, 200), (600, 200), (673, 200)], js) == []


def test_no_group_name_of_the_draw_table_breaks_in_two(site):
    js = """
    const t = one(".oddstable"), names = all("td:first-child", t);
    names[0].textContent = "Planeswalkers";
    await drawn();
    for (const n of names) ask(words(n).getClientRects().length === 1, "broken name", n.textContent);
    for (const d of all("td", t)) ask(box(d).r <= box(t.parentElement).r + 1, "out of the table", box(d).r);
    """
    sizes = [(320, 200), (360, 200), (320, 229), (360, 229), (390, 229), (412, 229), (360, 100)]
    assert faults(site, "/decks/42", sizes, js) == []
