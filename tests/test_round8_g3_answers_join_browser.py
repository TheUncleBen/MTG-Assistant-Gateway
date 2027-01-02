from __future__ import annotations

import pytest

from .round8_g3_measure import box_of, faults, served

pytest.importorskip("playwright")


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    with served(tmp_path_factory.mktemp("joined")) as s:
        yield s


def test_a_folded_text_never_ends_in_a_gap_between_two_paragraphs(site):
    js = """
    const f = one("#desc-body"), b = one(".ui-fold-more"), e = box(f);
    ask(!b.hidden && f.classList.contains("folded"), "folded");
    const seen = [...words(f).getClientRects()].filter((x) => x.width > 2 && x.bottom <= e.b + 1);
    const low = Math.max(...seen.map((x) => x.bottom)), h = seen[0].height;
    ask(e.b - low < h / 2, "empty room over the cut", e.b - low, h);
    b.click(); await drawn();
    ask(f.scrollHeight <= f.clientHeight + 1, "whole text after Show more", f.scrollHeight, f.clientHeight);
    """
    sizes = [(360, 100), (720, 100), (1280, 100), (1920, 100), (1280, 200), (1920, 200)]
    assert faults(site, "/decks/42", sizes, js) == []


def test_section_links_over_the_deck_settings_stand_in_columns(site):
    js = """
    const a = all(".ds-nav a").map(box), n = new Set(a.map((x) => Math.round(x.l))).size;
    ask(n === 3, "columns of the links", n);
    ask(Math.max(...a.map((x) => x.b)) - Math.min(...a.map((x) => x.t)) < 230, "height of the links");
    """
    assert faults(site, "/decks/42/settings", [(1100, 200), (1280, 200), (1920, 200)], js) == []


def test_the_cover_on_a_line_of_its_own_starts_at_the_left(site):
    js = """
    const c = one(".ds-cover"), p = box(one(".pv", c)), w = line(one(".pvbox .small", c)), e = box(c);
    if (box(one(".field", c)).t >= p.b) {
      ask(near(p.l, e.l), "picture at the edge", p.l, e.l);
      if (w.t >= p.b - 1) ask(near(w.l, e.l, 2), "words at the edge", w.l, e.l);
    }
    """
    sizes = [(360, 100), (360, 200), (600, 200), (984, 200), (1280, 200)]
    assert faults(site, "/decks/42/settings", sizes, js) == []


def test_the_withdraw_box_opens_with_its_sentence(site):
    js = """
    await drawn();
    const b = box(one("#withdraw .body"));
    const p = all("#withdraw form p").find((x) => /leaves/.test(x.textContent));
    ask(line(p).t >= b.t - 1, "first line of the sentence", line(p).t, b.t);
    """
    assert faults(site, "/decks/42", [(360, 200)], js, before=box_of("withdraw"), height=800) == []
