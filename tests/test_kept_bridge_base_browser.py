from __future__ import annotations

import pytest

from mtg_gateway.approve import APPROVAL_META_KEY

from .test_card_browser import PROPOSAL
from .test_card_browser import _open as open_proposal
from .test_cards_browser import COMPARE, DECK
from .test_kept_cardmenu_base_browser import BOX, DECK_RESULT, PICKER_RESULT, STYLE, card, chromium
from .waits import frame, poll, settled, sized

pytest.importorskip("playwright")

__all__ = ["card", "chromium"]

COMPARE_RESULT = {"structuredContent": COMPARE}

ADD = """([tag, text, css]) => {
  const e = document.createElement(tag);
  e.id = 'kt';
  e.style.cssText = css;
  e.textContent = text;
  document.getElementById('card').appendChild(e);
}"""

WIDTH_OF = """([text, tag]) => {
  const s = document.createElement(tag);
  s.textContent = text;
  s.style.cssText = 'position:absolute;width:max-content;white-space:nowrap;margin:0';
  document.getElementById('card').appendChild(s);
  const w = s.getBoundingClientRect().width;
  s.remove();
  return w;
}"""


def _text(inner, selector: str) -> str:
    return inner.evaluate("(s) => document.querySelector(s).textContent", selector)


def _redraw(inner) -> None:
    for _ in range(3):
        frame(inner)


def test_with_a_tick_box_the_picture_stands_beside_it_and_the_name_below_at_large_text(card) -> None:
    _, fl, _ = card("picker-card", PICKER_RESULT, width=360, text=2)
    row = fl.locator(".row").first
    tick, pic, name = (row.locator(s).evaluate(BOX) for s in (".ck", ".pic", ".name"))
    assert pic[0] >= tick[2] - 3 and pic[1] < tick[3] and tick[1] < pic[3], (tick, pic)
    assert name[1] >= max(pic[3], tick[3]) - 3 and name[0] <= tick[2], (tick, pic, name)


def test_an_unticked_row_fades_its_name_and_never_its_suggestions(card) -> None:
    _, fl, inner = card("picker-card", PICKER_RESULT)
    row = fl.locator(".row").nth(1)
    row.locator(".sugg .tile").first.click()
    row = fl.locator(".row").nth(1)
    row.locator("input.check").click()
    seen = "e => { let o = 1; for (; e; e = e.parentElement) o *= +getComputedStyle(e).opacity; return o; }"
    assert row.locator(".name").evaluate(seen) == 0.5
    assert row.locator(".sugg .tile").first.evaluate(seen) == 1


def test_a_rows_status_pill_is_filled_and_not_outlined(card) -> None:
    _, fl, _ = card("picker-card", PICKER_RESULT)
    pills = fl.locator(".row .name .pill")
    assert pills.count() == 3
    for i in range(3):
        assert pills.nth(i).evaluate(STYLE, "borderTopWidth") == "0px"
        assert pills.nth(i).evaluate(STYLE, "backgroundColor") != "rgba(0, 0, 0, 0)"


def _detail(fl):
    fl.locator(".row.cardrow").first.click()
    fl.locator("#dtext", has_text="Add").wait_for()
    return fl.locator("#detail")


def test_a_cards_detail_takes_the_cards_place_and_the_frame_grows_to_hold_all_of_it(card) -> None:
    page, fl, inner = card("deck-card", DECK_RESULT, deck=DECK)
    detail = _detail(fl)
    assert not fl.locator("#list").is_visible() and not fl.locator("#title").is_visible()
    height = detail.evaluate("e => e.scrollHeight")
    assert height > 600
    poll(page, lambda: page.locator("#f").bounding_box()["height"] >= height)
    frame(inner)
    link = fl.locator("#dacts a").evaluate(BOX)
    assert link[3] <= inner.evaluate("() => innerHeight")
    assert detail.evaluate("e => e.scrollHeight - e.clientHeight") <= 1


def test_every_line_of_a_long_title_stands_under_the_way_back(card) -> None:
    _, fl, inner = card("deck-card", DECK_RESULT, width=360, deck=DECK)
    _detail(fl)
    inner.evaluate(
        "() => { const h = document.getElementById('dname'); h.style.textWrap = 'wrap';"
        " h.textContent = 'ab '.repeat(70); }"
    )
    _redraw(inner)
    lines = fl.locator("#dname").evaluate(
        "e => { const r = document.createRange(); r.selectNodeContents(e);"
        " return [...r.getClientRects()].map(x => [x.top, x.right]); }"
    )
    button = fl.locator("#back").evaluate(BOX)
    assert len({top for top, _ in lines}) > 2, lines
    assert min(top for top, _ in lines) >= button[3], (lines, button)


def test_the_way_back_stands_alone_at_the_start_above_the_detail(card) -> None:
    _, fl, _ = card("picker-card", PICKER_RESULT)
    fl.locator(".row .picbtn").first.click()
    back = fl.locator("#back")
    back.wait_for()
    top = fl.locator(".backrow").evaluate(BOX)
    button = back.evaluate(BOX)
    caption = fl.locator("#dcap").evaluate(BOX)
    assert abs(button[0] - top[0]) <= 1 and button[3] <= caption[1], (top, button, caption)


SHARES_LINE = """([sel, first, second]) => {
  const node = document.querySelector(sel).firstChild;
  const top = (word) => {
    const at = node.nodeValue.indexOf(word);
    const r = document.createRange();
    r.setStart(node, at); r.setEnd(node, at + word.length);
    return Math.round(r.getClientRects()[0].top);
  };
  return top(first) === top(second);
}"""


def _shares_line(inner, selector: str, first: str, second: str) -> bool:
    return inner.evaluate(SHARES_LINE, [selector, first, second])


@pytest.mark.parametrize(
    "width,text,beside",
    [
        pytest.param(480, 1, False, id="without-room-for-both-the-words-go-below"),
        pytest.param(700, 1, True, id="with-room-for-both-beside-the-picture"),
        pytest.param(700, 2, False, id="at-200-percent-text-the-words-need-more-room"),
    ],
)
def test_the_picture_stands_beside_the_words_only_where_the_card_holds_both(
    card, width: int, text: int, beside: bool
) -> None:
    _, fl, inner = card("deck-card", DECK_RESULT, width=width, deck=DECK)
    _detail(fl)
    if text != 1:
        inner.evaluate(sized("() => { document.documentElement.style.fontSize = '32px'; }"))
    picture = fl.locator("#dpic .big").evaluate(BOX)
    words = fl.locator("#dtext").evaluate(BOX)
    assert (words[0] >= picture[2]) is beside, (picture, words)


LABELS = "es => es.map(e => { const r = document.createRange(); r.selectNodeContents(e);\
 const b = r.getBoundingClientRect(); return [b.left, b.right, b.bottom]; })"


@pytest.mark.parametrize("width", [360, 600])
def test_the_curve_keeps_room_under_it_for_its_labels_at_200_percent_text(card, width: int) -> None:
    _, fl, _ = card("deck-card", DECK_RESULT, width=width, text=2, deck=DECK)
    labels = fl.locator(".curve i").evaluate_all(LABELS)
    stats = fl.locator("#stat").evaluate(BOX)
    assert len(labels) == 8 and max(b for _, _, b in labels) <= stats[3] + 1, (labels, stats)


@pytest.mark.parametrize("width", [360, 420, 600])
def test_the_curves_labels_stand_8px_apart_at_200_percent_text(card, width: int) -> None:
    _, fl, _ = card("deck-card", DECK_RESULT, width=width, text=2, deck=DECK)
    labels = fl.locator(".curve i").evaluate_all(LABELS)
    gaps = [b[0] - a[1] for a, b in zip(labels, labels[1:], strict=False)]
    assert len(gaps) == 7 and min(gaps) >= 8, gaps


def test_filter_chips_stay_in_one_row_faded_where_more_of_them_lie(card) -> None:
    _, fl, inner = card("compare-card", COMPARE_RESULT, width=280)
    chips = fl.locator("#tabs")
    assert len({round(chips.locator("button").nth(i).evaluate(BOX)[1]) for i in range(3)}) == 1
    assert chips.evaluate("e => e.scrollWidth > e.clientWidth + 20")
    faded = chips.evaluate(STYLE, "maskImage")
    assert faded != "none"
    chips.evaluate("e => { e.scrollLeft = e.scrollWidth; }")
    _redraw(inner)
    assert chips.evaluate(STYLE, "maskImage") not in ("none", faded)


def test_chips_that_overflow_by_a_single_pixel_are_faded_too(card) -> None:
    _, fl, inner = card("compare-card", COMPARE_RESULT, width=700)
    chips = fl.locator("#tabs")
    assert chips.evaluate(STYLE, "maskImage") == "none"
    over = chips.evaluate(
        """e => {
          const end = e.lastElementChild.getBoundingClientRect().right - e.getBoundingClientRect().left;
          e.style.width = (Math.round(end) - 1) + 'px';
          e.dispatchEvent(new Event('scroll'));
          return e.scrollWidth - e.clientWidth;
        }"""
    )
    assert over == 1
    assert chips.evaluate(STYLE, "maskImage") != "none"


def test_the_host_is_never_told_a_size_it_already_has(card) -> None:
    page, _, inner = card("deck-card", DECK_RESULT, deck=DECK)
    sizes = (
        "() => window.log.filter(m => m.method === 'ui/notifications/size-changed')"
        ".map(m => [m.params.width, m.params.height])"
    )
    poll(page, lambda: len(page.evaluate(sizes)) > 0)
    inner.evaluate(
        "() => new Promise((done) => {"
        " document.getElementById('filter').dispatchEvent(new Event('input'));"
        " setTimeout(done, 200); })"
    )
    inner.evaluate(ADD, ["div", "more", "height:300px"])
    before = len(page.evaluate(sizes))
    poll(page, lambda: len(page.evaluate(sizes)) > before)
    told = page.evaluate(sizes)
    assert all(a != b for a, b in zip(told, told[1:], strict=False)), told


@pytest.mark.parametrize(
    "pill,glued",
    [
        pytest.param(True, False, id="the-pill-goes-with-the-last-word-as-it-is"),
        pytest.param(False, True, id="without-a-pill-no-word-is-left-alone"),
    ],
)
def test_a_wrapping_title_is_glued_only_where_no_count_follows_it(card, pill: bool, glued: bool) -> None:
    _, _, inner = card("deck-card", DECK_RESULT, deck=DECK)
    words = "Alpha bravo gamma delta"
    inner.evaluate(
        "([w, pill]) => { const h = document.getElementById('title');"
        " if (!pill) document.getElementById('count').style.display = 'none';"
        " h.parentElement.style.width = w + 'px'; h.parentElement.style.textWrap = 'wrap'; }",
        [inner.evaluate(WIDTH_OF, [words, "h1"]) - 5, pill],
    )
    inner.evaluate("(w) => { document.getElementById('title').textContent = w; }", words)
    _redraw(inner)
    assert _shares_line(inner, "#title", "gamma", "delta") is glued


def test_a_gap_already_glued_is_never_followed_by_a_second_one(card) -> None:
    _, _, inner = card("deck-card", DECK_RESULT, deck=DECK)
    width = inner.evaluate(WIDTH_OF, ["Commanderdeck battlefield", "h2"]) + 4
    text = "Commanderdeck battlefield wide\xa0open"
    inner.evaluate(ADD, ["h2", text, f"width:{width}px;margin:0;text-wrap:wrap"])
    _redraw(inner)
    assert _shares_line(inner, "#kt", "wide", "open")
    assert _shares_line(inner, "#kt", "Commanderdeck", "battlefield")


def test_two_words_too_wide_for_one_line_get_their_space_back_instead_of_breaking(card) -> None:
    _, _, inner = card("deck-card", DECK_RESULT, deck=DECK)
    words = "An Counterbalancing Interdimensional"
    width = inner.evaluate(WIDTH_OF, ["An Counterbalancing", "h1"]) + 4
    inner.evaluate(ADD, ["h1", words, f"width:{width}px;margin:0;text-wrap:wrap"])
    _redraw(inner)
    assert _shares_line(inner, "#kt", "An", "Counterbalancing")
    assert not _shares_line(inner, "#kt", "Counterbalancing", "Interdimensional")


def test_a_wider_card_tries_again_the_space_it_gave_back(card) -> None:
    page, _, inner = card("deck-card", DECK_RESULT, deck=DECK)
    words = "An Counterbalancing Interdimensional"
    narrow = inner.evaluate(WIDTH_OF, ["An Counterbalancing", "h1"]) + 4
    wide = inner.evaluate(WIDTH_OF, ["Counterbalancing Interdimensional", "h1"]) + 10
    inner.evaluate(ADD, ["h1", words, "margin:0;text-wrap:wrap"])
    frame_of = "(w) => { document.getElementById('f').style.width = w + 'px'; }"
    edges = 600 - inner.evaluate("() => document.getElementById('kt').getBoundingClientRect().width")
    page.evaluate(frame_of, narrow + edges)
    poll(inner.page, lambda: inner.evaluate("() => innerWidth") < 600)
    _redraw(inner)
    assert _shares_line(inner, "#kt", "An", "Counterbalancing")
    page.evaluate(frame_of, wide + edges)
    poll(page, lambda: _shares_line(inner, "#kt", "Counterbalancing", "Interdimensional"))
    assert not _shares_line(inner, "#kt", "An", "Counterbalancing")


@pytest.mark.parametrize(
    "tag", ["code", "pre", "textarea", pytest.param("p", id="plain-text-is-the-control")]
)
def test_glue_leaves_code_and_fields_as_written(card, tag: str) -> None:
    _, _, inner = card("deck-card", DECK_RESULT, deck=DECK)
    words = "3 cards · mine"
    inner.evaluate(ADD, [tag, words, ""])
    inner.evaluate(ADD, ["span", "after", ""])
    _redraw(inner)
    assert (_text(inner, tag + "#kt") == words) is (tag != "p")


def test_a_number_in_a_cards_name_is_not_glued_to_the_next_word(card) -> None:
    _, _, inner = card("deck-card", DECK_RESULT, deck=DECK)
    inner.evaluate(ADD, ["span", "3 cards of the sun", ""])
    inner.evaluate(
        "() => { const n = document.getElementById('kt').cloneNode(true);"
        " n.id = 'kn'; n.className = 'name'; document.getElementById('card').appendChild(n);"
        " document.getElementById('kt').textContent = '3 cards of the sun';"
        " n.textContent = '3 cards of the sun'; }"
    )
    _redraw(inner)
    assert _text(inner, "#kt").startswith("3\xa0cards")
    assert _text(inner, "#kn").startswith("3 cards")


def _proposal(chromium, **over):
    page = chromium.new_page()
    result = {"structuredContent": {**PROPOSAL, **over}, "_meta": {APPROVAL_META_KEY: "c"}}
    fl = open_proposal(page, result)
    fl.locator("#risk:not(.hidden)").wait_for()
    inner = page.frames[1]
    settled(inner)
    return page, fl, inner


def test_the_words_of_a_head_pill_never_part(chromium) -> None:
    page, fl, inner = _proposal(chromium, risk="takes your own press to apply")
    inner.evaluate("() => { document.querySelector('.head').style.width = '240px'; }")
    _redraw(inner)
    tops = fl.locator("#risk").evaluate(
        "e => { const r = document.createRange(); r.selectNodeContents(e.lastChild);"
        " return [...new Set([...r.getClientRects()].map(x => Math.round(x.top)))]; }"
    )
    page.close()
    assert len(tops) == 1, tops


def test_a_value_a_card_draws_into_a_pill_is_shown_as_text_never_as_markup(chromium) -> None:
    page, fl, _ = _proposal(chromium, risk="<b>bold</b>")
    risk = fl.locator("#risk")
    assert risk.locator("b").count() == 0
    assert risk.inner_text() == "<b>bold</b>"
    page.close()
