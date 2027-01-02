from __future__ import annotations

import copy

import pytest

from . import ui_cards as C
from . import ui_matrix as M
from .test_consent_browser import _chromium_or_skip, _launch
from .waits import frame, settled

pytest.importorskip("playwright")


@pytest.fixture
def card():
    from playwright.sync_api import sync_playwright

    exe = _chromium_or_skip()
    with sync_playwright() as p:
        browser = _launch(p, exe)

        def show(key: str, width: int = 744, text: int = 1, change=None, then: bool = True):
            case = next(c for c in C.cases() if c[0] == key)
            _, tool, result, ready, routes, act = case
            result = copy.deepcopy(result)
            if change:
                change(result)
            page = browser.new_page(viewport={"width": width, "height": 900})
            shown = C._open(page, key, tool, result, routes, width - 16, "light")
            shown.locator(ready).first.wait_for()
            if act and then:
                act(shown)
            inner = page.frames[1]
            if text > 1:
                inner.evaluate(M.TEXT_SCALE, text)
            settled(inner)
            for _ in range(3):
                frame(inner)
            return shown, inner

        yield show
        browser.close()


def _said(loc) -> str:
    return " ".join(loc.inner_text().replace("\xa0", " ").split())


def _box(loc) -> dict[str, float]:
    box = loc.bounding_box()
    return {**box, "r": box["x"] + box["width"], "b": box["y"] + box["height"]}


TORN = """() => [...document.querySelectorAll('.sub, .cap, .s, .v')].flatMap(e => {
  const w = document.createTreeWalker(e, 4), out = []; let t;
  while ((t = w.nextNode())) {
    if (!t.data.includes('·')) continue;
    const room = e.getBoundingClientRect().width;
    for (const m of t.data.matchAll(/[^·]+/g)) {
      const words = m[0].trim();
      if (!/\\s/.test(words) || words.split(/\\s+/).length > 5) continue;
      const g = document.createRange(), at = m.index + m[0].indexOf(words);
      g.setStart(t, at); g.setEnd(t, at + words.length);
      const q = [...g.getClientRects()].filter(r => r.width > 0);
      if (new Set(q.map(r => Math.round(r.top))).size > 1
        && q.reduce((n, r) => n + r.width, 0)
        < room - 1.2 * parseFloat(getComputedStyle(e).fontSize)) out.push(words);
    } } return out; })"""


@pytest.mark.parametrize("key", ["deck", "deck-detail", "printings-chosen", "search", "decklist", "compare"])
def test_a_fact_keeps_its_words_together(card, key: str) -> None:
    torn = []
    for width in (336, 360, 412, 600, 673, 800, 984):
        for text in (1, 2):
            torn += [(width, text, t) for t in card(key, width, text)[1].evaluate(TORN)]
    assert torn == []


def test_pictures_keeps_its_own_width_where_the_field_has_room(card) -> None:
    for width in (600, 1280):
        shown, _ = card("deck", width)
        field, button = _box(shown.locator(".srch")), _box(shown.locator("#viewbtn"))
        assert field["width"] > 3 * button["width"] and abs(field["y"] - button["y"]) <= 1, (field, button)


def test_the_bars_of_a_mana_curve_grow_with_the_text(card) -> None:
    for key, bar in (("deck", ".curve b"), ("stats", ".bars .bar")):
        high = [
            max(card(key, 984, text)[0].locator(bar).evaluate_all("e => e.map(x => x.offsetHeight)"))
            for text in (1, 2)
        ]
        assert high[1] >= 1.9 * high[0], (key, high)


PEEK = """() => { const n = document.querySelector('.chips');
  const end = n.getBoundingClientRect().left + n.clientWidth;
  const cut = [...n.children].find(b => b.getBoundingClientRect().right > end + .5);
  return cut ? end - cut.getBoundingClientRect().left : 99; }"""


@pytest.mark.parametrize(
    ("key", "width", "text"),
    [("compare", 673, 2), ("printings", 344, 1), ("printings", 360, 2), ("compare", 600, 2)],
)
def test_a_part_of_the_next_chip_shows_where_the_row_goes_on(card, key: str, width: int, text: int) -> None:
    assert card(key, width, text)[1].evaluate(PEEK) >= 30


def test_a_count_has_one_form_in_the_deck_card(card) -> None:
    shown, _ = card("deck-detail")
    assert _said(shown.locator("#dname")).endswith(" ×1")
    shown, _ = card("deck")
    shown.locator("#viewbtn").click()
    caps = shown.locator("#grid .tile .cap")
    assert caps.count() and all(" ×" in _said(c) and "× " not in _said(c) for c in caps.all())


def test_suggestions_keep_no_empty_line_under_short_names(card) -> None:
    shown, inner = card("picker")
    look = """() => { const c = document.querySelector('.sugg .tile .cap');
      const g = document.createRange();
      g.selectNodeContents(c);
      return c.getBoundingClientRect().height - g.getBoundingClientRect().height; }"""
    assert abs(inner.evaluate(look)) <= 2
    long = "Asmoranomardicadaistinaculdacar and the Cook of the Lower Kitchens"
    inner.evaluate("n => { document.querySelector('.sugg .tile .cap').textContent = n; }", long)
    high = shown.locator(".sugg .tile").evaluate_all("e => e.map(x => Math.round(x.offsetHeight))")
    assert len(set(high)) == 1


def test_a_corrected_name_says_so_once_and_labels_start_with_a_capital(card) -> None:
    def note(result) -> None:
        row = next(r for r in result["_meta"]["mtg/card"]["rows"] if r["status"] == "fuzzy")
        row["note"] = "name corrected"

    shown, _ = card("picker", change=note)
    row = shown.locator(".row", has_text="Corrected")
    assert "name corrected" not in _said(row) and "read as “" in _said(row)
    for key in ("picker", "scan"):
        labels = card(key)[0].locator(".pill").all_inner_texts()
        assert labels and all(t.strip()[0].isupper() for t in labels), labels


def test_bigger_pictures_stands_at_the_end_of_the_chips_where_both_fit(card) -> None:
    for width, text in ((600, 1), (1280, 1), (1280, 2)):
        shown, _ = card("printings", width, text)
        chips, button = _box(shown.locator("#finish")), _box(shown.locator("#bigger"))
        bar = _box(shown.locator("#toolbar"))
        assert chips["r"] <= button["x"] and abs(button["r"] - bar["r"]) <= 1, (width, text, button)
        assert button["width"] < bar["width"] / 2


@pytest.mark.parametrize("width", [352, 360])
def test_bigger_pictures_gives_up_side_room_before_it_breaks(card, width: int) -> None:
    lines = card("printings", width, 2)[1].evaluate(
        "() => { const g = document.createRange(); g.selectNodeContents(document.querySelector('#bigger'));"
        " return g.getClientRects().length; }"
    )
    assert lines == 1


def test_finishes_stand_in_one_order(card) -> None:
    shown, _ = card("printings")
    assert [_said(b) for b in shown.locator("#finish button").all()] == [
        "Any finish",
        "Normal",
        "Foil",
        "Etched",
    ]


def test_a_card_that_leaves_the_deck_has_a_label_and_a_number(card) -> None:
    shown, inner = card("proposal")
    row = shown.locator(".chg", has_text="Counterspell")
    assert _said(row.locator(".name")) == "Move out of deck 1 Counterspell"
    fill = "e => getComputedStyle(e).backgroundColor"
    assert row.locator(".verb").evaluate(fill) != "rgba(0, 0, 0, 0)"
    assert "leaves the deck" in _said(row)


def test_open_in_the_app_stands_beside_the_decks_name_where_there_is_room(card) -> None:
    for width, beside in ((360, False), (600, True), (1280, True)):
        shown, _ = card("search", width)
        name, link = _box(shown.locator(".row.deck .name").first), _box(shown.locator(".links a").first)
        row = _box(shown.locator(".row.deck").first)
        assert (link["y"] < name["b"]) is beside, (width, name, link)
        if beside:
            assert link["x"] > name["x"] and row["r"] - link["r"] <= 14


def test_points_to_look_at_start_with_a_capital(card) -> None:
    def problem(result) -> None:
        checks = result["structuredContent"]["stats"].setdefault("checks", {})
        checks.update(legal=False, problems=["bracket set to 2 but 3 is likely", "Banned: Sol Ring"])

    shown, _ = card("stats", change=problem)
    assert [_said(x) for x in shown.locator("#verdict li").all()] == [
        "Bracket set to 2 but 3 is likely",
        "Banned: Sol Ring",
    ]


def test_the_question_has_the_same_words_in_both_cards(card) -> None:
    waiting, _ = card("waiting-confirm")
    proposal, _ = card("proposal-also")
    first = "Apply these 2 changes to this deck, oldest first? "
    assert _said(waiting.locator("#confirm-text")).startswith(first)
    assert _said(proposal.locator("#also-text")).startswith(first)
    assert "Held: #3 it depends on was rejected. It is checked again." in _said(
        proposal.locator("#also-list")
    )

    def two_decks(result) -> None:
        sc = result["structuredContent"]
        sc.pop("deck_id", None)
        for i, x in enumerate(sc["waiting"]):
            x["deck_id"] = str(40 + i)

    both, _ = card("waiting-confirm", change=two_decks)
    assert _said(both.locator("#confirm-text")).startswith("Apply these 2 changes, oldest first? ")


def test_review_all_waits_until_the_open_question_is_answered(card) -> None:
    shown, _ = card("waiting-confirm")
    link = shown.locator("#actions a", has_text="Review all")
    assert link.count() == 0
    shown.locator("#cancel").click()
    assert link.is_visible()


def test_a_lone_review_fills_its_line_where_it_stands_below_the_words(card) -> None:
    look = """() => [...document.querySelectorAll('.wl li')].map(li => {
      const a = li.querySelector('.what').getBoundingClientRect(),
      b = li.querySelector('.btns').getBoundingClientRect(), all = [...li.querySelectorAll('.btns > *')];
      const r = all[0].getBoundingClientRect();
      return [all.length, b.top >= a.bottom - 1, r.width >= b.width - 1,
        r.width / li.getBoundingClientRect().width > .8]; })"""
    below = 0
    for width, text in ((360, 1), (600, 1), (600, 2), (673, 2), (1280, 1)):
        for n, under, fills, wide in card("waiting", width, text)[1].evaluate(look):
            if n == 1:
                below += under
                assert not under or (fills and wide), (width, text)
                assert under or not wide
    assert below >= 2


def test_the_waiting_card_names_the_button_that_was_pressed(card) -> None:
    shown, inner = card("waiting-confirm")
    inner.evaluate("""() => {
      const ask = window.Bridge.request, done = {ok: true, state: 'done', summary: 'Applied 2.'};
      window.Bridge.request = (m, a) => m === 'tools/call'
        ? Promise.resolve({structuredContent: done}) : ask(m, a);
    }""")
    shown.locator("#go:not(:disabled)").click()
    told = "m => m.method === 'ui/update-model-context'"
    inner.page.wait_for_function(f"() => window.log.some({told})")
    said = inner.page.evaluate(
        f"() => window.log.filter({told}).map(m => m.params.content[0].text).join(' ')"
    )
    assert "pressed “Apply 2 changes” on the waiting changes card" in said, said


def test_a_lost_answer_leaves_the_way_to_the_proposals_page(card) -> None:
    shown, inner = card("waiting-confirm")
    inner.evaluate("() => { window.Bridge.request = () => Promise.reject(new Error('lost')); }")
    shown.locator("#go:not(:disabled)").click()
    shown.locator("#status.err").wait_for()
    assert shown.locator("#actions a", has_text="Review all").is_visible()
    assert shown.locator("#apply-all").is_enabled() and shown.locator("#confirm").is_hidden()


def test_a_change_decided_in_its_row_closes_the_open_question(card) -> None:
    shown, inner = card("waiting-confirm")
    done = "{structuredContent: {ok: true, state: 'applied'}}"
    inner.evaluate(f"() => {{ window.Bridge.request = () => Promise.resolve({done}); }}")
    shown.locator(".wl li").first.get_by_role("button", name="Apply").click()
    shown.locator("#status.ok").wait_for()
    assert shown.locator("#confirm").is_hidden()


@pytest.mark.parametrize("text", [1, 2])
def test_a_long_deck_name_stays_inside_the_way_back(card, text: int) -> None:
    _, inner = card("deck-detail", 360, text)
    name = "Asmoranomardicadaistinaculdacar" * 2
    inner.evaluate("n => { document.querySelector('#backname').textContent = n; }", name)
    frame(inner)
    page = "() => [document.documentElement.scrollWidth, document.documentElement.clientWidth]"
    wide, room = inner.evaluate(page)
    assert wide <= room


DOTS = """() => [...document.querySelectorAll('.sub, .cap, .s, .v, #dcap *, #dcap')]
  .flatMap(e => [...e.childNodes]
  .filter(t => t.nodeType === 3 && e.getClientRects().length).flatMap(t => {
    const g = document.createRange(), out = [];
    for (let at = t.data.indexOf('·'); at > 1; at = t.data.indexOf('·', at + 1)) {
      const r = k => { g.setStart(t, k); g.setEnd(t, k + 1); return g.getBoundingClientRect(); };
      if (r(at).top > r(at - 2).bottom - 2) out.push(t.data.slice(0, at + 1)); }
    return out; }))"""


@pytest.mark.parametrize("key", ["deck", "deck-detail", "printings", "printings-chosen"])
def test_no_line_starts_with_a_dot(card, key: str) -> None:
    for width in (352, 360, 376, 412):
        assert card(key, width, 2)[1].evaluate(DOTS) == [], width
