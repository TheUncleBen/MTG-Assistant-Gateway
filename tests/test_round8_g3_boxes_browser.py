from __future__ import annotations

import pytest

from .round8_g3_measure import READ, box_of, faults, page_at, printings_of, served, viewer_of
from .waits import settled, still

pytest.importorskip("playwright")
DECK = "/decks/42?view=table"


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    with served(tmp_path_factory.mktemp("boxes")) as s:
        yield s


def _third(page) -> None:
    printings_of("Sol Ring")(page)
    page.locator(".pptile").nth(2).click()
    page.locator(".pppreview .ppacts .ppuse").wait_for()
    settled(page)
    still(page)


def _opened(page) -> None:
    printings_of("Sol Ring")(page)
    page.locator(".pppreview .ppacts .ppuse").wait_for()
    settled(page)
    still(page)


def _first(page) -> None:
    printings_of("Sol Ring")(page)
    page.locator(".pptile").first.click()
    page.locator(".pppreview .ppacts .ppuse").wait_for()
    settled(page)
    still(page)


def test_viewer_name_stands_beside_the_x_from_600_px(site):
    js = """
    const n = line(one(".cardview h3")), x = box(one(".cardview .close")), p = box(one(".cardview .pane"));
    ask(near(n.y, x.y, 2.5), "name and x", n.y, x.y);
    ask(n.t - p.t < 24, "strip over the name", n.t - p.t);
    """
    assert faults(site, DECK, [(600, 100), (673, 100)], js, before=viewer_of("Aesi")) == []


def test_viewer_and_printings_titles_stand_level_with_the_x(site):
    js = """
    const n = line(one(".cardview h3")), x = box(one(".cardview .close"));
    ask(near(n.y, x.y, 2.5), "name and x", n.y, x.y);
    ask(near(x.w, x.h, 0.6), "round x", x.w, x.h);
    """
    sizes = [(412, 200), (600, 200), (720, 200), (884, 200), (984, 200), (1280, 200)]
    assert faults(site, DECK, sizes, js, before=viewer_of("Sol Ring")) == []
    js = """
    const n = line(one(".printpick h2")), x = box(one(".printpick .close"));
    ask(near(n.y, x.y, 2.5), "title and x", n.y, x.y);
    """
    assert faults(site, DECK, [(360, 200), (600, 200), (884, 200)], js, before=printings_of("Sol Ring")) == []


def test_viewer_arrow_of_printings_is_as_large_as_the_others(site):
    js = """
    const size = (e, p) => parseFloat(getComputedStyle(e, p).width) + (getComputedStyle(e,
      p).boxSizing === "border-box" ? 0 : 1000);
    const a = size(one(".cardview .printrow .chev")), b = size(all(".cardview .more > .cv-disc")[0],
      "::after");
    ask(near(a, b, 0.3), "arrows", a, b);
    """
    assert faults(site, DECK, [(412, 100), (1280, 100)], js, before=viewer_of("Aesi")) == []


def test_viewer_uses_the_room_beside_the_picture_on_a_laptop_at_large_text(site):
    js = """
    const p = box(one(".cardview .pane")), n = line(one(".cardview h3")), b = box(one(".cardview .box"));
    ask(p.r < n.l && p.l - b.l < 60, "picture beside the words", p.l, p.r, n.l);
    """
    assert faults(site, DECK, [(1280, 200)], js, before=viewer_of("Aesi"), height=720) == []


def test_viewer_price_history_and_formats_on_a_small_phone(site):
    js = """
    const b = one(".cardview .box"), i = one(".cardview .info");
    i.insertAdjacentHTML("beforeend",
      "<div class='prices' id='probe'><table><tr><th>Day</th><th>Price</th></tr>" +
      "<tr><td>Dec 31, 2026</td><td>$1,235.50</td></tr></table></div>" +
                "<dl class='facts' id='facts'><dt>Legal in</dt>" +
      "<dd class='legal'><span class='chips'><span class='pill'>Commander</span></span></dd></dl>");
    const th = all("#probe th"), td = all("#probe td"), t = box(one("#probe"));
    ask(th.length === 2, "headings of the prices", th.length);
    for (const x of [...th, ...td]) {
      ask(words(x).getClientRects().length === 1, "lines of " + x.textContent, words(x).getClientRects().length);
      ask(line(x).r <= t.r + 1, "past the edge: " + x.textContent, line(x).r, t.r);
    }
    const w = words(one("#facts .pill")).getClientRects();
    ask(w.length === 1, "lines of the format", w.length);
    """
    sizes = [(360, 190), (360, 200), (375, 200)]
    assert faults(site, DECK, sizes, js, before=viewer_of("Aesi")) == []


def test_printings_list_grows_with_the_box_at_large_text(site):
    js = """
    const s = one(".ppscroll");
    ask(s.scrollHeight <= s.clientHeight + 2 || getComputedStyle(s).overflowY === "visible",
      "list scrolls by itself",
        s.scrollHeight, s.clientHeight);
    const b = one(".ppbox"); b.scrollTop = b.scrollHeight; await drawn();
    const t = all(".pptile"), last = box(t[t.length - 1]), e = box(b);
    ask(last.b <= e.b + 1, "last printing in reach", last.b, e.b);
    """
    sizes = [(360, 200), (412, 200), (600, 200), (720, 200), (800, 200), (884, 200)]
    assert faults(site, DECK, sizes, js, before=printings_of("Sol Ring")) == []


def test_chosen_printing_keeps_its_name_and_price_over_the_buttons(site):
    js = """
    const a = box(one(".ppacts"));
    for (const s of ["h3", ".ppline", ".ppprices dd"]) {
      const e = line(one(".pppreview " + s));
      ask(e.b <= a.t + 1, s + " under the buttons", e.b, a.t);
    }
    """
    assert faults(site, DECK, [(984, 200)], js, before=_opened) == []
    assert faults(site, DECK, [(1280, 200)], js, before=_opened, height=720) == []


def test_chosen_printing_prices_use_the_whole_pane_at_large_text(site):
    js = """
    const p = box(one(".ppbig")), d = all(".pppreview .ppprices dd");
    for (const x of d) ask(words(x).getClientRects().length <= 1, "lines of a price",
      words(x).getClientRects().length);
    for (const x of all(".pppreview .ppprices dt")) ask(near(line(x).l, p.l, 2), "start of the prices",
      line(x).l, p.l);
    """
    assert faults(site, DECK, [(984, 200)], js, before=_third) == []


def test_finish_choices_stand_on_one_line(site):
    js = """
    const f = all(".ppfinish .ppfin").map(box);
    ask(f.length === 2 && near(f[0].t, f[1].t, 2), "Normal and Foil", f[0].t, f[1].t);
    const a = all(".ppfinish input").map(box), l = line(one(".ppfinish legend"));
    ask(a[0].l >= l.r || near(a[0].l, l.l, 4), "start of the choices", a[0].l, l.l);
    """
    assert faults(site, DECK, [(1280, 100)], js, before=_third, height=800) == []
    assert faults(site, DECK, [(984, 200)], js, before=_third) == []


def test_printings_edges_are_level(site):
    js = """
    const q = box(one(".ppsearch")), t = all(".pptile").map(box), s = box(one(".ppcount .sizeseg"));
    ask(near(Math.min(...t.map((x) => x.l)), q.l, 1), "left edge of the cards",
      Math.min(...t.map((x) => x.l)), q.l);
    const a = one(".pppreview .ppacts");
    if (a && a.getClientRects().length) {
      const u = all("button", a).map((x) => box(x).r);
      const end = Math.max(s.r, box(one(".ppmain")).r);
      ask(near(Math.max(...u), end, 1.5), "right edge of the buttons", Math.max(...u), end);
    }
    """
    assert faults(site, DECK, [(600, 100), (884, 100), (884, 200)], js, before=printings_of("Sol Ring")) == []
    assert faults(site, DECK, [(1280, 100), (1920, 200)], js, before=_first, height=1080) == []


def test_printings_tile_without_a_price_and_tag_gap(site):
    js = """
    const d = one(".pptile .unpriced-big"), p = all(".pptile .ppprice:not(.none)")[0];
    ask(em(d) >= em(document.documentElement) * 1.2, "size of the dash", em(d), em(document.documentElement));
    for (const t of all(".pptile")) {
      const c = one(".ppchips", t), q = one(".ppprice", t);
      if (c && q) ask(line(q).t - box(c).b >= 3, "room over the price", line(q).t, box(c).b);
    }
    """
    assert (
        faults(site, DECK, [(412, 100), (800, 100), (1280, 100)], js, before=printings_of("Sol Ring")) == []
    )


def test_printings_pick_lists_stand_two_a_line_on_folds_at_large_text(site):
    js = """
    const b = all(".ppfilters .msel-btn").map(box);
    ask(near(b[0].t, b[1].t, 3), "first two lists", b[0].t, b[1].t);
    """
    sizes = [(600, 200), (673, 200), (720, 200), (800, 200)]
    assert faults(site, DECK, sizes, js, before=printings_of("Sol Ring")) == []


def test_printings_size_switch_ends_its_row(site):
    js = """
    const s = box(one(".ppcount .sizeseg")), c = box(one(".ppcount"));
    ask(near(s.r, c.r, 1.5), "switch at the right", s.r, c.r);
    const n = line(one(".ppstatus"));
    if (innerWidth === 412) ask(near(n.y, s.y, 6), "count and switch on one line", n.y, s.y);
    """
    sizes = [(360, 200), (412, 200), (600, 200)]
    assert faults(site, DECK, sizes, js, before=printings_of("Sol Ring")) == []


def test_lone_printings_button_grows_with_the_text(site):
    with page_at(site, "/decks/47?view=table", 984, 200) as page:
        page.evaluate(
            """() => {
              document.body.insertAdjacentHTML("beforeend",
                "<div class='printpick open' id='lone'><div class='ppbox'>" +
                "<div class='ppmain'><div class='ppscroll'></div>" +
                "<div class='pppreview'><div class='ppinfo'><h3>Set</h3></div>" +
                "<div class='ppacts'><button class='btn ppback'>Back to printings</button>" +
                "<button class='btn-primary ppwatch'>Watch this printing</button>" +
                "</div></div></div></div></div>");
            }"""
        )
        high = page.locator("#lone .ppwatch").evaluate("(e) => e.getBoundingClientRect().height")
        other = page.locator(".toolbar button, .toolbar .btn").first.evaluate(
            "(e) => e.getBoundingClientRect().height"
        )
        assert high >= other - 2, (high, other)


def test_tag_of_the_chosen_printing_keeps_room(site):
    js = """
    const c = one(".pppreview .ppchips"), l = line(one(".pppreview .ppline"), true);
    ask(box(c).t - l.b >= 5, "room over the tag", box(c).t - l.b);
    """
    assert faults(site, DECK, [(1920, 200)], js, before=_third, height=1080) == []


QUIET = """
for (const p of all(ID + " p.muted.small")) {
  const s = one("svg.i", p); if (!s) continue;
  const w = [...p.childNodes].filter((n) => n !== s && n.textContent.trim())[0], r = document.createRange();
  r.selectNodeContents(w);
  const q = [...r.getClientRects()].filter((x) => x.width > 2), first = (q[0].top + q[0].bottom) / 2;
  ask(near(box(s).y, first, 1.6), "picture beside its first line", box(s).y, first);
  for (const x of q) ask(x.left >= box(s).r, "words under the picture", x.left, box(s).r);
}
"""


@pytest.mark.parametrize("which", ["help", "report", "clone", "package", "contest"])
def test_quiet_lines_stand_beside_their_picture(site, which):
    js = QUIET.replace("ID", f'"#{which}"')
    sizes = [(360, 100), (1280, 100), (360, 200), (673, 200)]
    assert faults(site, "/decks/42", sizes, js, before=box_of(which)) == []


def test_registration_sheet_fields_keep_one_gap_on_phones(site):
    js = """
    const f = all("#pdf .dx-two .field").map(box), gaps = [];
    for (let i = 1; i < f.length; i++) gaps.push(f[i].t - f[i - 1].b);
    gaps.push(box(one("#pdf .dx-two ~ .field")).t - f[f.length - 1].b);
    const down = gaps.filter((g) => g > 0);
    ask(down.length > 3 && Math.max(...down) - Math.min(...down) < 1.5, "gaps", ...down);
    """
    assert faults(site, "/decks/42", [(360, 100), (412, 100), (600, 100)], js, before=box_of("pdf")) == []


def test_labels_keep_one_gap_to_their_fields(site):
    js = """
    const gaps = all("#pdf .field").map((f) => {
      const l = one("label, .lbl", f), i = one("input, select, .msel-btn", f);
      return l && i && i.getClientRects().length ? box(i).t - line(l, true).b : null;
    }).filter((x) => x !== null);
    ask(Math.max(...gaps) - Math.min(...gaps) < 1.5 && Math.max(...gaps) < 9, "gap under the label", ...gaps);
    """
    assert faults(site, "/decks/42", [(412, 100), (1280, 100)], js, before=box_of("pdf")) == []


def test_empty_package_list_has_the_inset_of_other_panels(site):
    js = """
    const e = one("#package .ui-empty"), p = all("p", e)[0] || e, css = getComputedStyle(e);
    ask(near(line(p).l - box(e).l, parseFloat(css.paddingLeft) + parseFloat(css.borderLeftWidth), 1.5),
      "inset", line(p).l - box(e).l,
        parseFloat(css.paddingLeft));
    """
    with page_at(site, "/decks/42", 1280) as page:
        box_of("package")(page)
        page.locator("#package .dx-mine .tree").wait_for()
        page.evaluate(
            """() => { document.querySelector("#package .dx-mine .tree").innerHTML =
              "<div class='ui-empty'><p>You have no packages yet.</p>" +
                "<p>Make one on the Decks page.</p></div>"; }"""
        )
        assert page.evaluate("async () => {" + READ + "\n" + js + "\nreturn bad; }") == []


def test_printings_count_shares_its_line_with_the_size_switch(site):
    js = """
    const s = box(one(".ppcount .sizeseg")), t = one(".ppstatus");
    ask(near(box(t).y, s.y, 2), "short count beside the switch", box(t).y, s.y);
    if (innerWidth < 900) {
      t.innerHTML = "<span>8 printings. 2 digital-only or preview printings hidden.</span>";
      await drawn();
      const w = box(one(".ppcount .sizeseg"));
      ask(near(box(t).y, w.y, 2) && box(t).r <= w.l, "long count beside the switch", box(t).y, w.y);
    }
    """
    sizes = [
        (360, 100),
        (412, 100),
        (600, 200),
        (720, 200),
        (900, 200),
        (940, 200),
        (984, 200),
        (1040, 200),
        (1100, 200),
    ]
    assert faults(site, DECK, sizes, js, before=printings_of("Sol Ring")) == []
