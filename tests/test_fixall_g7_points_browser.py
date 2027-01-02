from __future__ import annotations

import pytest

from .test_kept_printings_card_bridge_browser import browser, page  # noqa: F401
from .ui_cards import _open, cases
from .waits import expect, frame, poll, sized

pytest.importorskip("playwright")

SEEN = """(e) => {
  const r = e.getBoundingClientRect();
  return {left: r.left, right: r.right, top: r.top, bottom: r.bottom, width: r.width, height: r.height};
}"""
WORDS = """(e) => {
  const g = document.createRange(); g.selectNodeContents(e);
  const all = [...g.getClientRects()].filter((q) => q.width);
  return {left: Math.min(...all.map((q) => q.left)), right: Math.max(...all.map((q) => q.right)),
          top: Math.min(...all.map((q) => q.top)), bottom: Math.max(...all.map((q) => q.bottom)),
          lines: new Set(all.map((q) => Math.round(q.top / 6))).size};
}"""


def _card(page, key: str, width: int = 600, scale: float = 1, **more):  # noqa: F811
    _, name, result, ready, routes, then = next(c for c in cases() if c[0] == key)
    content = result.get("structuredContent")
    if more:
        result = {**result, "structuredContent": {**content, **more}}
    card = _open(page, key, name, result, routes, width, "light")
    card.locator(ready).first.wait_for()
    if then:
        then(card)
    for inner in page.frames:
        frame(inner)
    if scale != 1:
        card.locator("html").evaluate(sized(f"e => {{ e.style.fontSize = '{scale * 100}%'; }}"))
    return card


def _said(place) -> str:
    return place.inner_text().replace("\xa0", " ").replace("\u2060", "")


def _rows(places) -> list[list[tuple[str, dict]]]:
    out: list[list[tuple[str, dict]]] = []
    seen = [(_said(b), b.evaluate(SEEN)) for b in places.all() if b.is_visible()]
    for one in sorted(seen, key=lambda s: (round(s[1]["top"]), s[1]["left"])):
        if out and abs(out[-1][0][1]["top"] - one[1]["top"]) < 3:
            out[-1].append(one)
        else:
            out.append([one])
    return out


def _names(rows) -> list[list[str]]:
    return [[name.replace("\n", " ") for name, _ in row] for row in rows]


def _even(rows) -> bool:
    return all(max(b["width"] for _, b in row) - min(b["width"] for _, b in row) <= 1.5 for row in rows)


def test_p27_the_account_cards_values_begin_with_a_capital(page) -> None:  # noqa: F811
    for key, said in (("account", "Not linked"), ("account-ready", "Linked as ")):
        card = _card(page, key)
        facts = _said(card.locator(".facts"))
        assert said in facts and "\nOn" in facts and "Version 20" in facts, facts
    card = _card(page, "account", writes_enabled=False)
    assert "Switched off on this gateway" in _said(card.locator(".facts"))


def test_p28_p29_the_compare_card_has_plain_counts_and_a_noun(page) -> None:  # noqa: F811
    card = _card(page, "compare")
    colors = set()
    for tab in card.locator("#tabs button").all()[:2]:
        tab.click()
        colors.add(card.locator("#list .qty").first.evaluate("e => getComputedStyle(e).color"))
    muted = card.locator("#summary").evaluate("e => getComputedStyle(e).color")
    assert colors == {muted}
    assert _said(card.locator(".head .badge")) == "96 in both"


def test_p30_the_curves_numbers_are_11_px(page) -> None:  # noqa: F811
    card = _card(page, "deck", 360)
    assert card.locator(".curve i").first.evaluate("e => parseFloat(getComputedStyle(e).fontSize)") >= 11
    boxes = [i.evaluate(WORDS) for i in card.locator(".curve i").all()]
    assert all(a["right"] <= b["left"] for a, b in zip(boxes, boxes[1:], strict=False)), boxes
    card = _card(page, "deck", 320, 2)
    curve, last = card.locator(".curve").first.evaluate(SEEN), card.locator(".curve span").last.evaluate(SEEN)
    room = card.locator(".toolbar, #toolbar").first.evaluate(SEEN)
    assert max(curve["right"], last["right"]) <= room["right"] + 0.5, (curve, last, room)


@pytest.mark.parametrize("key", ["deck-detail", "printings-chosen", "picker-detail"])
def test_p31_p37_the_picture_is_centred_or_has_the_words_level_beside_it(page, key: str) -> None:  # noqa: F811
    for width, scale in ((520, 1), (600, 1), (600, 2), (900, 1), (1280, 1)):
        card = _card(page, key, width, scale)
        box = card.locator(".detail .body").evaluate(SEEN)
        pic = card.locator(".detail .big").evaluate(SEEN)
        assert pic["width"] == min(400, box["width"])
        beside = key != "picker-detail" and box["width"] >= 412 + 12 * 16 * scale
        if beside:
            words = card.locator(".detail .body > :last-child p:visible").first.evaluate(WORDS)
            assert words["left"] > pic["right"] and abs(words["top"] - pic["top"]) <= 6, (words, pic)
            assert words["left"] - pic["right"] <= 16
        elif key == "picker-detail" or width < 600 or scale == 2:
            assert abs((pic["left"] - box["left"]) - (box["right"] - pic["right"])) <= 1.5, (pic, box)


def test_p32_p33_the_card_views_title_has_even_room_and_the_x_ends_at_the_edge(page) -> None:  # noqa: F811
    for key in ("deck-detail", "deck-detail-long"):
        card = _card(page, key, 360)
        top = card.locator(".detail .top")
        room, words = top.evaluate(SEEN), top.locator("h1").evaluate(WORDS)
        assert abs((words["top"] - room["top"]) - (room["bottom"] - words["bottom"])) <= 2, (words, room)
        drawn, edge = top.locator(".bx svg").evaluate(SEEN), card.locator(".detail .big").evaluate(SEEN)
        press = top.locator(".bx").evaluate(SEEN)
        assert abs(edge["right"] - drawn["right"]) <= 4, (drawn, edge)
        assert press["width"] >= 44 and press["right"] <= card.locator("html").evaluate(SEEN)["right"]


def test_p34_a_deck_without_facts_has_no_empty_line(page) -> None:  # noqa: F811
    card = _card(page, "decklist", 360)
    assert card.locator(".row").count() == 2
    assert [s for s in card.locator(".row .sub").all() if not _said(s).strip()] == []


def test_p35_the_tag_takes_a_line_of_its_own_before_the_title_splits_for_it(page) -> None:  # noqa: F811
    card = _card(page, "decklist", 360, 2)
    title, tag = card.locator(".head h1").evaluate(WORDS), card.locator(".head .badge").evaluate(SEEN)
    assert title["lines"] == 1 and tag["top"] >= title["bottom"] - 4, (title, tag)
    start = card.locator(".head h1").evaluate(SEEN)["left"]
    assert abs(tag["left"] - start) <= 1
    card = _card(page, "decklist", 360)
    title, tag = card.locator(".head h1").evaluate(WORDS), card.locator(".head .badge").evaluate(SEEN)
    assert tag["top"] < title["bottom"], (title, tag)


def test_p36_the_line_under_the_title_has_one_form(page) -> None:  # noqa: F811
    assert _said(_card(page, "decklist").locator("#summary")) == "By alice · Open one in the app"
    assert _said(_card(page, "search").locator("#summary")) == "Showing 1 of about 1,000"
    assert _said(_card(page, "deck").locator("#summary")).startswith("By alice · Tap a card for its picture")
    assert _said(_card(page, "stats").locator("#summary")).startswith("By alice · ")


@pytest.mark.parametrize(
    ("key", "name"), [("picker-detail", "Sol Ring"), ("printings-chosen", "Sol Ring · CMM #411")]
)
def test_p38_the_cards_name_is_the_only_heading_of_the_card_view(page, key: str, name: str) -> None:  # noqa: F811
    card = _card(page, key)
    assert [_said(h) for h in card.locator("h1:visible").all()] == [name]
    card.locator("#back").click()
    expect(card.locator(".head h1")).to_be_visible()


def test_p39_the_printings_toolbar_has_two_forms(page) -> None:  # noqa: F811
    forms = {}
    for width in range(320, 1000, 40):
        card = _card(page, "printings", width)
        search, chips, button = (
            card.locator(s).evaluate(SEEN)
            for s in ("#toolbar .srch", "#toolbar .chips.finish", "#toolbar > button >> nth=0")
        )
        beside = button["top"] < chips["bottom"] and button["left"] >= chips["right"]
        below = button["top"] >= chips["bottom"]
        first = search["bottom"] <= min(chips["top"], button["top"])
        forms[width] = "wide" if first and beside else "rows" if first and below else "other"
    order = list(forms.values())
    assert "other" not in order and order == sorted(order), forms
    assert set(order) == {"rows", "wide"}


def test_p40_a_printings_caption_has_its_number_on_a_line_of_its_own(page) -> None:  # noqa: F811
    card = _card(page, "printings", 600)
    for cap in card.locator(".tile .cap").all():
        number = cap.locator("b").evaluate(WORDS)
        both = cap.evaluate(WORDS)
        assert number["lines"] == 1 and both["bottom"] >= number["bottom"] + 8, _said(cap)
        assert abs(number["left"] - cap.evaluate(SEEN)["left"]) < 12


def test_p42_all_rows_of_a_change_stack_when_one_needs_it(page) -> None:  # noqa: F811
    card = _card(page, "proposal", 340, 2)
    rows = card.locator(".changes .chg:not(.nopic)")
    assert rows.count() == 3
    poll(page, lambda: card.locator(".chg.wordy").count() == 3)
    for row in rows.all():
        pic, name = row.locator(".pic").evaluate(SEEN), row.locator(".name").evaluate(WORDS)
        assert name["top"] >= pic["bottom"] - 1 and name["left"] <= pic["left"] + 2, (pic, name)


def test_p43_p44_p45_the_statistics_card(page) -> None:  # noqa: F811
    card = _card(page, "stats", 900)
    assert "colors: symbols and sources" in _said(card.locator("body")).lower()
    edge = "e => getComputedStyle(e).borderTopColor"
    probe = """(e) => { const d = document.createElement('i'); d.style.color = 'var(--control-border)';
      e.append(d); const c = getComputedStyle(d).color; d.remove(); return c; }"""
    meter = card.locator(".colours .meter").last
    assert meter.evaluate(edge) == card.locator("body").evaluate(probe)
    bars = [b.evaluate(SEEN) for b in card.locator(".bars > *").all()]
    middles = [(b["left"] + b["right"]) / 2 for b in bars]
    assert max(b - a for a, b in zip(middles, middles[1:], strict=False)) <= 90, middles


def test_p50_the_colour_bars_use_the_phones_form_when_there_is_little_room(page) -> None:  # noqa: F811
    card = _card(page, "stats", 600, 2)
    assert card.locator(".colours .meter").first.evaluate(SEEN)["width"] >= 250


@pytest.mark.parametrize(("width", "scale"), [(360, 1), (360, 2), (600, 1), (600, 2), (900, 1)])
def test_p47_p48_p49_the_waiting_cards_buttons(page, width: int, scale: int) -> None:  # noqa: F811
    card = _card(page, "waiting", width, scale)
    for i in (0, 1):
        rows = _rows(card.locator(".wl .btns").nth(i).locator("button, a"))
        assert _even(rows), rows
        flat = [n for row in rows for n in row]
        if len(rows) == 1:
            assert _names(rows) == [["Review", "Reject", "Apply"]]
        else:
            assert flat[0][0] in ("Apply", "Reject") and _names(rows)[-1] == ["Review"], _names(rows)
            assert _names(rows)[0][-1] == "Apply"
    end = _rows(card.locator("#actions > *"))
    assert _even(end), end
    assert _names(end) == ([["Review all", "Apply 2"]] if len(end) == 1 else [["Apply 2"], ["Review all"]])


@pytest.mark.parametrize("width", [340, 360, 600, 900])
@pytest.mark.parametrize("scale", [1, 2])
@pytest.mark.parametrize(
    "key", ["proposal", "proposal-also", "waiting-confirm", "deck", "stats", "printings-chosen"]
)
def test_buttons_share_a_row_evenly_and_the_main_one_leads(page, key: str, width: int, scale: int) -> None:  # noqa: F811
    card = _card(page, key, width, scale)
    for box in card.locator(".actions").all():
        rows = _rows(box.locator(":scope > button, :scope > a"))
        if not rows:
            continue
        assert _even(rows), rows
        main = [_said(b).replace("\n", " ") for b in box.locator(":scope > .primary").all() if b.is_visible()]
        if main:
            assert _names(rows)[0][-1] == main[0], (_names(rows), main)
        room = box.evaluate(SEEN)
        assert abs(room["right"] - rows[0][-1][1]["right"]) <= 1.5, (rows, room)


def test_p142_add_and_remove_are_filled_labels(page) -> None:  # noqa: F811
    card = _card(page, "proposal")
    fill = "e => getComputedStyle(e).backgroundColor"
    add, remove = (card.locator(f".{k} .verb").first.evaluate(fill) for k in ("add", "remove"))
    assert "rgba(0, 0, 0, 0)" not in (add, remove) and add != remove


def test_p297_a_card_with_two_equal_faces_is_named_once(page) -> None:  # noqa: F811
    twin = "Sol Ring // Sol Ring"
    data = next(c for c in cases() if c[0] == "scan")[2]["structuredContent"]
    items = [{"quantity": 1, "name": twin, "card": {"name": twin}}, {"quantity": 1, "name": "Fire // Ice"}]
    card = _card(page, "scan", **{**data, "items": items})
    names = [_said(n).split("\n")[0].strip() for n in card.locator(".row .name").all()]
    assert sorted(names) == ["Fire // Ice", "Sol Ring"]
    card = _card(page, "compare", added=[], removed=[{"name": twin, "quantity": 1}], changed=[])
    assert _said(card.locator("#list .name").first) == "Sol Ring"
    sc = next(c for c in cases() if c[0] == "proposal")[2]["structuredContent"]
    rows = [{"kind": "category", "name": twin, "before": "Ramp", "after": "Draw"}]
    card = _card(page, "proposal", **{**sc, "rows": rows, "rows_total": 1})
    assert "//" not in _said(card.locator(".changes"))
    said = card.locator("html").evaluate("() => ['A // A', 'A // B', 'A', null].map(window.Bridge.oneName)")
    assert said == ["A", "A // B", "A", ""]


def test_the_keyboard_goes_through_the_buttons_as_they_are_seen(page) -> None:  # noqa: F811
    for key, width, scale in (
        ("proposal", 340, 1),
        ("proposal", 340, 2),
        ("waiting", 360, 2),
        ("stats", 360, 1),
    ):
        card = _card(page, key, width, scale)
        for box in card.locator(".actions, .btns").all():
            rows = _rows(box.locator(":scope > button, :scope > a"))
            seen = [n for row in _names(rows) for n in row]
            dom = [_said(b).replace("\n", " ") for b in box.locator(":scope > *").all() if b.is_visible()]
            assert seen == dom, (key, width, scale)


def test_a_focused_button_keeps_the_focus_when_the_buttons_change_places(page) -> None:  # noqa: F811
    card = _card(page, "proposal", 900)
    card.locator("#actions > *").first.focus()
    name = "() => document.activeElement.textContent"
    before = card.locator("html").evaluate(name)
    page.evaluate("() => { document.getElementById('f').style.width = '340px'; }")
    poll(page, lambda: card.locator("#actions.wrapped").count() == 1)
    assert card.locator("html").evaluate(name) == before


def test_the_buttons_follow_a_font_the_app_sends_later(page) -> None:  # noqa: F811
    card = _card(page, "proposal", 520)
    look = "() => [...document.querySelectorAll('#actions > *')].map((e) => e.getBoundingClientRect().top)"
    send = """(font) => document.querySelector('iframe').contentWindow.postMessage({ jsonrpc: '2.0',
      method: 'ui/notifications/host-context-changed',
      params: { styles: { variables: { '--font-sans': font } } } }, '*')"""
    inner = page.frames[1]
    lines = lambda: len({round(t) for t in inner.evaluate(look)})  # noqa: E731
    for font, one in (('"Liberation Sans"', True), ("monospace", False), ('"Liberation Sans"', True)):
        page.evaluate(send, font)
        poll(page, lambda one=one: (lines() == 1) is one)
    assert card.locator("#actions > .primary").count() == 1
