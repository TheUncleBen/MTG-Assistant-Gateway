from __future__ import annotations

import pytest

from .round8_g3_measure import box_of, faults, printings_of, served

pytest.importorskip("playwright")


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    with served(tmp_path_factory.mktemp("join")) as s:
        yield s


def test_stacks_marks_stand_under_the_name_and_the_name_stays_readable(site):
    js = """
    const p = all(".deckview.stacks .c > .ph").find((x) => /Aesi/.test(x.textContent));
    const n = one(".nm", p), low = line(n, true).b, c = p.closest(".c");
    ask(em(n) >= 9, "size of the name", em(n));
    const m = all(".corner .owned, .corner .finish, .owned, .finish", c);
    ask(m.length > 1, "marks", m.length);
    for (const x of m) ask(box(x).t >= low - 2, "mark over the name", box(x).t, low);
    """
    sizes = [(360, 100), (720, 100), (1280, 100), (360, 200), (600, 200), (1280, 200)]
    assert faults(site, "/decks/42?view=stacks", sizes, js) == []


def test_export_switch_keeps_its_own_width_and_even_gaps(site):
    js = """
    const t = one("#export [role=tablist]"), a = all("[role=tab]", t).map(box);
    ask(Math.max(...a.map((x) => x.w)) < 200, "width of a tab", ...a.map((x) => x.w));
    const s = box(t), x = box(one("#export textarea")), b = Math.min(...all("#export .acts button").map((y) =>
      box(y).t));
    ask(near(x.t - s.b, 14, 4), "room over the list", x.t - s.b);
    """
    assert faults(site, "/decks/42", [(884, 100), (1280, 100)], js, before=box_of("export")) == []


def test_printings_box_with_one_row_of_cards_ends_under_it(site):
    js = """
    const b = one(".ppbox"), t = all(".pptile").map(box), low = Math.max(...t.map((x) => x.b));
    const rows = new Set(t.map((x) => Math.round(x.t))).size;
    if (rows === 1) ask(box(b).b - low < 60, "empty room under the cards", box(b).b - low);
    """
    sizes = [(720, 100), (800, 100), (884, 100)]
    assert faults(site, "/decks/42?view=table", sizes, js, before=printings_of("Sol Ring")) == []


@pytest.mark.parametrize(
    ("width", "height"),
    [(900, 600), (900, 640), (940, 860), (984, 860), (1280, 720), (1280, 860), (1700, 1080), (1920, 860)],
)
def test_printings_at_large_text_scroll_once_and_show_choice_and_button(site, width, height):
    js = """
    const b = one(".ppbox"), s = one(".ppscroll"), a = box(one(".ppuse")), e = box(b);
    ask(a.b <= e.b, "button out of view", a.b, e.b);
    for (const x of innerHeight < 700 ? ["h3"] : ["h3", ".ppline", ".ppprices dd"]) {
      const w = line(one(".pppreview " + x), true);
      ask(w.b <= a.t + 1, x + " under the button", w.b, a.t);
    }
    if (b.scrollHeight > b.clientHeight + 2) {
      ask(s.scrollHeight <= s.clientHeight + 2, "list scrolls by itself", s.scrollHeight, s.clientHeight);
    }
    b.scrollTop = b.scrollHeight; await wait(200);
    const t = all(".pptile"), strip = box(one(".ppbox .close"));
    const name = line(one(".pppreview h3")).t;
    if (b.scrollTop && innerHeight > 600) ask(name >= strip.b - 2, "name under the strip", name, strip.b);
    if (b.scrollTop) ask(box(t[t.length - 1]).b <= box(b).b + 1, "last printing", box(t[t.length - 1]).b);
    """
    path = "/decks/42?view=table"
    assert faults(site, path, [(width, 200)], js, before=printings_of("Sol Ring"), height=height) == []


def test_stacks_with_a_long_heading_come_to_rest(site):
    js = """
    const d = one(".deckview.stacks"), seen = [];
    one(".stackhead .title").textContent = "Planeswalkers";
    await wait(600);
    for (let i = 0; i < 25; i++) { await wait(80); seen.push(d.style.getPropertyValue("--head-w")); }
    ask(new Set(seen).size === 1, "column width keeps changing", [...new Set(seen)].join("|"));
    """
    sizes = [(1272, 200), (1290, 200), (1320, 200)]
    assert faults(site, "/decks/42?view=stacks", sizes, js) == []
