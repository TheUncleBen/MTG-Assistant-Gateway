from __future__ import annotations

import pytest

from .round8_g3_measure import box_of, faults, served, viewer_of

pytest.importorskip("playwright")


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    with served(tmp_path_factory.mktemp("check")) as s:
        yield s


def _keep(page) -> None:
    page.locator("[data-act=keep]").click()


def test_goldfish_main_button_has_its_own_line_on_phones_and_the_size_switch_ends_its_line(site):
    js = """
    const b = all(".gf-controls > button"), main = box(b.find((x) => x.classList.contains("btn-primary")));
    const rest = b.filter((x) => !x.classList.contains("btn-primary")).map(box), seg = box(one(".gf-size"));
    if (innerWidth < 560) rest.forEach((r) => ask(r.t >= main.b, "beside the main button", r.t, main.b));
    for (const a of rest) for (const c of rest) {
      if (near(a.t, c.t, 2)) ask(near(a.w, c.w, 1.5), "width", a.w, c.w);
    }
    [main, ...rest].filter((r) => r.b > seg.t && r.t < seg.b).forEach((r) =>
      ask(r.r <= seg.l + 1, "right of the size switch", r.r, seg.l));
    ask(box(one(".gf-controls")).r - seg.r < 4, "end of the line", box(one(".gf-controls")).r - seg.r);
    """
    sizes = [(w, 100) for w in (360, 412, 599, 600, 640, 673, 720, 1280)]
    assert faults(site, "/decks/42/goldfish", sizes, js) == []
    assert faults(site, "/decks/42/goldfish", sizes, js, before=_keep) == []


def test_brewer_cost_shares_a_line_with_the_name_or_its_marks_wherever_it_fits(site):
    js = """
    for (const r of all(".row.brew")) {
      const m = one(".mc", r), nl = one(".nl", r);
      if (!m || !m.childElementCount) continue;
      const q = [...words(nl).getClientRects()].filter((x) => x.width > 1);
      const low = Math.max(...q.map((x) => x.bottom)), end = Math.max(...q.filter((x) => x.bottom > low - 12)
        .map((x) => x.right), ...all(".nl > :not(.name)", r).map((x) => box(x)).filter((x) => x.b > low - 20)
        .map((x) => x.r));
      const room = box(one(".bd > .n", r)).r - end, c = box(m);
      if (room > c.w + 11) ask(c.t < low, one(".name", r).textContent + " cost under its free line", room,
        c.w);
    }
    """
    sizes = [(w, 200) for w in (360, 412, 884, 940, 984, 1920)]
    assert faults(site, "/decks/42?view=brewer", sizes, js) == []


def test_text_view_price_stays_beside_its_set_and_cost_keeps_room(site):
    js = """
    for (const r of all(".deckview ul.rows .row")) {
      const s = one(".set", r), p = one(".price", r), c = one(".mc", r), n = one(".name", r);
      if (!s || !p || !s.textContent.trim()) continue;
      ask(p && Math.abs(box(s).y - box(p).y) < 8, n.textContent + " price alone", box(s).y, box(p).y);
      if (c && c.childElementCount) ask(box(c).t >= line(n, true).b - 3, n.textContent + " cost at the name",
        box(c).t, line(n, true).b);
    }
    """
    assert faults(site, "/decks/42?view=text", [(360, 200)], js) == []


def test_compare_names_start_at_one_place_for_one_and_two_digits(site):
    js = """
    const r = all(".cmp-long .cmp-t .tr").filter((x) => one(".kebab", x) && one(".q", x));
    one(".q", r[1]).textContent = "12";
    const at = r.slice(0, 4).map((x) => box(one(".cardlink", x)).l);
    at.forEach((x) => ask(near(x, at[0]), "start of the name", x, at[0]));
    """
    assert faults(site, "/decks/42/compare?with=49", [(360, 200)], js) == []


def test_scroll_view_costs_stand_at_one_place(site):
    js = """
    const t = all(".deckview .c .ph").filter((x) => /Acidic|Coiling/.test(x.textContent)).slice(0, 2);
    const at = t.map((x) => line(one(".nm", x)).t - box(one(".mana", x)).t);
    ask(t.length === 2 && near(at[0], at[1], 3), "cost against its name", ...at);
    """
    assert faults(site, "/decks/49?view=scroll", [(360, 100), (600, 100), (673, 100)], js) == []


def test_export_sentence_keeps_room_to_the_list(site):
    js = """
    one("#export textarea").insertAdjacentHTML("beforebegin", "<p class='muted small xcustom'>x y z</p>");
    const g = box(one("#export textarea")).t - box(one("#export .xcustom")).b;
    ask(g >= 6, "room under the sentence", g);
    """
    assert faults(site, "/decks/42", [(360, 100), (1280, 100)], js, before=box_of("export")) == []


def test_viewer_shows_two_columns_from_940_and_prices_stay_in_view(site):
    two = """
    ask(box(one(".cardview .pane")).r < line(one(".cardview h3")).l, "picture beside the words",
      box(one(".cardview .pane")).r, line(one(".cardview h3")).l);
    """
    sizes = [(940, 200), (984, 200), (1040, 200)]
    assert faults(site, "/decks/42?view=table", sizes, two, before=viewer_of("Aesi")) == []
    js = """
    const i = one(".cardview .info");
    i.insertAdjacentHTML("beforeend",
      "<div class='prices' id='probe'><table><tr><th>Day</th><th>Price</th></tr>" +
      "<tr><th scope='row'>Dec 31, 2026</th><td>$1,235.50</td></tr></table></div>" +
      "<dl class='facts' id='facts'><dt>Legal in</dt><dd class='legal'><span class='chips'>" +
      "<span class='pill'>Commander</span></span></dd></dl>");
    const r = all("#probe tr")[1];
    ask(box(r).w > 100 && box(one("th", r)).w > 40, "day in view", box(r).w, box(one("th", r)).w);
    const w = words(one("#facts .pill")).getClientRects();
    ask(w.length === 1, "lines of the format", w.length);
    """
    sizes = [(360, 200), (412, 200), (600, 200)]
    assert faults(site, "/decks/42?view=table", sizes, js, before=viewer_of("Aesi")) == []


def test_no_packages_panel_is_as_wide_as_the_fields(site):
    js = """
    const e = one("#package .dx-mine .ui-empty");
    if (e && e.getClientRects().length) {
      const f = all("#package .body .field").map(box).filter((x) => x.w > 100)[0];
      ask(near(box(e).l, f.l, 1), "left edge", box(e).l, f.l);
    }
    """
    assert faults(site, "/decks/42", [(360, 100), (1280, 100)], js, before=box_of("package")) == []
