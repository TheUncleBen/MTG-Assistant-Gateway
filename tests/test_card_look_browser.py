# ruff: noqa: E501
from __future__ import annotations

import copy

import pytest

from . import shared_parts as SP
from . import test_card_rows_browser as R
from . import ui_cards as C
from . import ui_matrix as M
from .test_card_rows_browser import browser  # noqa: F401
from .waits import frame

PHONE, WIDE = M.DISPLAYS[0], next(d for d in M.DISPLAYS if d.key == "laptop")
FOLD = next(d for d in M.DISPLAYS if d.key == "fold-673")
FLAT = "() => document.body.innerText.replace(/\\u00a0/g, ' ')"
BOX = "e => { const b = e.getBoundingClientRect(); return [b.left, b.top, b.right, b.bottom]; }"
PAD = "e => parseFloat(getComputedStyle(e).paddingLeft)"
EDGE = "e => getComputedStyle(e).borderTopColor"
LAST = """s => [...document.querySelectorAll(s)].flatMap(e => { const w = document.createTreeWalker(e, 4), out = [];
  for (let t = w.nextNode(); t; t = w.nextNode()) { let at = 0;
    for (const line of t.nodeValue.split('\\n')) { const from = at; at += line.length + 1;
      const words = [...line.matchAll(/[^ \\u00a0]+/g)].map(m => { const g = document.createRange();
        g.setStart(t, from + m.index); g.setEnd(t, from + m.index + m[0].length); return [m[0], g.getBoundingClientRect().top]; });
      const n = words.length; if (n > 2 && words[n - 1][1] > words[n - 2][1] + 4) out.push(words[n - 1][0]); } }
  return out; })"""
RULES = (
    "Flying, vigilance and protection from every other color\n"
    "Whenever a land enters the battlefield under your control, draw a card and gain two life.\n"
    "At the beginning of your upkeep, each opponent loses one life for each creature you control."
)


def _case(key: str, change=None) -> tuple:
    case = copy.deepcopy(R._cases()[key][:5]) + (R._cases()[key][5],)
    if change:
        change(case[2]["structuredContent"])
    return case


def _card(browser, key: str, display: M.Display = PHONE, text: float = 1, change=None, plain: bool = False):  # noqa: F811
    case = _case(key, change)
    return R._show(browser, key, display, text, "", (*case[:5], None) if plain else case)


def _one(browser, key: str, script: str, *args, **kw):  # noqa: F811
    ctx, _, inner = _card(browser, key, **kw)
    got = inner.evaluate(script, *args)
    ctx.close()
    return got


def _each(inner, selector: str, script: str) -> list:
    return [e.evaluate(script) for e in inner.query_selector_all(selector) if e.is_visible()]


def test_no_card_draws_its_own_version_of_a_shared_part() -> None:
    own = [hit for hit in SP.found() if hit[0].startswith("static/cards/")]
    assert own == []


@pytest.mark.parametrize("theme", M.THEMES)
def test_every_edge_of_a_cards_controls_stands_out_three_to_one(theme: str) -> None:
    got = C.sweep(displays=[PHONE], themes=(theme,), texts=(1,), kinds={"ctl-contrast"}, ends=False)
    assert got.errors == [] and [f.line() for f in got.findings] == []


def test_a_chosen_chip_and_a_pressed_button_have_their_own_edge(browser) -> None:  # noqa: F811
    ctx, _, inner = _card(browser, "printings")
    on = inner.locator("#finish [aria-pressed=true]").evaluate(EDGE)
    off = inner.locator("#finish [aria-pressed=false]").first.evaluate(EDGE)
    inner.locator("#bigger").click()
    assert inner.locator("#bigger").evaluate(EDGE) == on != off
    ctx.close()


def test_every_field_shows_its_hint_in_the_muted_color(browser) -> None:  # noqa: F811
    look = "() => { const e = document.querySelector('#filter'); return [getComputedStyle(e, '::placeholder').color, getComputedStyle(document.querySelector('.sum')).color]; }"
    for key in ("deck", "printings"):
        hint, muted = _one(browser, key, look)
        assert hint == muted, key


@pytest.mark.parametrize("key", ["deck", "decklist"])
def test_a_decks_colors_are_named_lettered_and_grow(browser, key: str) -> None:  # noqa: F811
    look = """() => { const p = document.querySelector('.pips'); return [p.getAttribute('role'), p.getAttribute('aria-label'),
      p.textContent, p.firstChild.getBoundingClientRect().width]; }"""
    one, two = (_one(browser, key, look, text=text) for text in (1, 2))
    assert one[0] == "img" and one[2]
    assert all(name in one[1] for name in ("blue", "green")) and set(one[2]) >= {"U", "G"}
    assert two[3] >= 1.9 * one[3]


@pytest.mark.parametrize(
    ("app", "archidekt", "said"),
    [(True, False, "in the app"), (False, True, "on Archidekt"), (False, False, None)],
)
def test_the_deck_list_names_only_the_links_its_rows_have(
    browser,  # noqa: F811
    app: bool,
    archidekt: bool,
    said: str | None,
) -> None:
    def change(sc: dict) -> None:
        for d in sc["decks"]:
            d["gateway_url"], d["id"] = ("https://mtg.test/decks/1", "1") if app else (None, None)
            d["url"] = "https://archidekt.com/decks/1" if archidekt else None

    ctx, _, inner = _card(browser, "decklist", change=change)
    line = " ".join(inner.locator("#summary").inner_text().replace("\xa0", " ").split())
    links = " ".join(inner.locator("#list").inner_text().replace("\xa0", " ").split())
    ctx.close()
    for words, there in (("in the app", app), ("on Archidekt", archidekt and not app)):
        assert (words in line) is there, (line, links)
    assert said is None or said in line


def test_the_picker_asks_only_for_names_without_a_pick(browser) -> None:  # noqa: F811
    ctx, _, inner = _card(browser, "picker")
    note = inner.locator("#note")
    assert note.is_visible()
    for _ in range(inner.locator(".sugg").count()):
        inner.locator(".sugg button:visible").first.click()
        frame(inner)
    assert "suggestion" not in note.inner_text() if note.is_visible() else True
    ctx.close()


def test_a_name_nothing_was_found_for_is_said_to_be_left_out(browser) -> None:  # noqa: F811
    case = _case("picker")
    for row in case[2]["_meta"]["mtg/card"]["rows"]:
        row["suggestions"] = []
    ctx, _, inner = R._show(browser, "picker", PHONE, 1, "", case)
    note = " ".join(inner.locator("#note").inner_text().replace("\xa0", " ").split())
    ctx.close()
    assert "left out" in note and "pick" not in note.lower(), note


@pytest.mark.parametrize("key", ["picker-detail", "printings-chosen"])
def test_an_opened_card_hides_the_lists_words_and_starts_with_the_way_back(browser, key: str) -> None:  # noqa: F811
    ctx, _, inner = _card(browser, key)
    assert not inner.locator("#summary").is_visible()
    assert inner.locator("#back").evaluate(BOX)[3] <= inner.locator("#dname").evaluate(BOX)[1]
    ctx.close()


def test_a_proposals_groups_add_up_to_its_summary(browser) -> None:  # noqa: F811
    ctx, _, inner = _card(browser, "proposal")
    heads = [h.inner_text().lower() for h in inner.query_selector_all(".changes .group")]
    assert "1 added, 2 removed" in inner.locator("#summary").inner_text().replace("\xa0", " ")
    assert heads == ["added (1)", "removed (2)"]
    assert "move out of deck" in inner.locator(".changes").inner_text().replace("\xa0", " ").lower()
    ctx.close()


def test_a_long_proposals_groups_follow_the_servers_counts(browser) -> None:  # noqa: F811
    def change(sc: dict) -> None:
        sc["rows"] = [
            *(
                {
                    "kind": "category",
                    "name": f"Card {n}",
                    "before": "Main",
                    "after": "Maybeboard",
                    "leaves": True,
                }
                for n in range(5)
            ),
            *({"kind": "add", "name": f"New {n}", "qty": 1} for n in range(3)),
        ]
        sc["rows_total"] = 14
        sc["rows_summary"] = {"groups": {"add": 7, "remove": 7}}

    ctx, _, inner = _card(browser, "proposal", change=change)
    heads = [h.inner_text().lower() for h in inner.query_selector_all(".changes .group")]
    ctx.close()
    assert heads == ["added (7)", "removed (7)"]


def test_a_settings_row_is_no_taller_than_its_lines(browser) -> None:  # noqa: F811
    def change(sc: dict) -> None:
        sc["kind"] = "details"
        sc["rows"] = [{"kind": "detail", "field": "Name", "before": "A", "after": "B"}]
        sc.pop("rows_total", None)

    assert (
        _one(
            browser,
            "proposal",
            "() => getComputedStyle(document.querySelector('.changes .chg')).rowGap",
            change=change,
        )
        == "0px"
    )


def test_a_new_decks_format_reads_by_its_name(browser) -> None:  # noqa: F811
    def change(sc: dict) -> None:
        sc["kind"] = "create_deck"
        sc["rows"] = [
            {
                "kind": "new_deck",
                "name": "Mine",
                "format": "paupercommander",
                "format_label": "Pauper EDH",
                "cards": 100,
            }
        ]
        sc.pop("card_summary", None)

    said = _one(browser, "proposal", FLAT, change=change)
    assert said.count("Pauper EDH") == 2 and "paupercommander" not in said


def test_printings_without_pictures_are_one_box_of_full_rows(browser) -> None:  # noqa: F811
    look = """() => { const g = document.querySelector('#grid'); g.className = 'grid list'; const r = g.getBoundingClientRect();
      return [getComputedStyle(g).borderTopWidth, ...[...g.querySelectorAll('.tile')].map(e => Math.round(r.width - e.getBoundingClientRect().width))]; }"""
    edge, *short = _one(browser, "printings", look)
    assert edge == "0px" and short and set(short) == {0}


def _luminance(rgb: list[float]) -> float:
    part = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in (c / 255 for c in rgb)]
    return 0.2126 * part[0] + 0.7152 * part[1] + 0.0722 * part[2]


def test_a_picker_without_pictures_keeps_edges_and_counts_in_place(browser) -> None:  # noqa: F811
    look = """() => { document.getElementById('card').classList.add('nopics');
      const c = document.createElement('canvas').getContext('2d', {willReadFrequently: true});
      const rgb = v => { c.fillStyle = v; c.fillRect(0, 0, 1, 1); return [...c.getImageData(0, 0, 1, 1).data].slice(0, 3); };
      const [one, two] = document.querySelectorAll('.sugg .tile'); two.classList.add('picked');
      const edge = e => rgb(getComputedStyle(e).borderTopColor);
      return [edge(one), rgb(getComputedStyle(document.querySelector('.card')).backgroundColor), edge(two), rgb(getComputedStyle(two).color),
        [...document.querySelectorAll('.row')].map(r => Math.round(r.getBoundingClientRect().right - r.querySelector('.qty').getBoundingClientRect().right))]; }"""
    edge, ground, picked, words, gaps = _one(browser, "picker", look)
    low, high = sorted((_luminance(edge), _luminance(ground)))
    assert (high + 0.05) / (low + 0.05) >= 3
    assert picked == words
    assert set(gaps) == {10}, gaps


def test_one_long_name_moves_all_rows_of_a_proposal(browser) -> None:  # noqa: F811
    def change(sc: dict) -> None:
        sc["rows"] = [
            {"kind": "add", "name": n, "qty": 1} for n in ("Asmoranomardicadaistinaculdacar", "Opt")
        ]
        sc.pop("rows_total", None)

    look = "() => [...document.querySelectorAll('.changes .chg')].map(e => e.classList.contains('wordy'))"
    assert _one(browser, "proposal", look, change=change) == [True, True]


@pytest.mark.parametrize("text", [1, 2])
def test_a_buttons_wrapped_words_are_centred_with_room_around_them(browser, text: int) -> None:  # noqa: F811
    look = """() => [...document.querySelectorAll('button:not(.tile, .picbtn, .bx, .row, .backcap, .more), a.link')].filter(e => e.getClientRects().length).map(e => {
      const s = getComputedStyle(e); return [e.innerText, s.textAlign, parseFloat(s.paddingTop), parseFloat(s.paddingBottom)]; })"""
    for key in ("proposal", "waiting", "scan", "decklist"):
        got = _one(browser, key, look, text=text)
        assert got and all(a == "center" and up >= 4.8 * text and up == down for _, a, up, down in got), (
            key,
            got,
        )


@pytest.mark.parametrize("key", ["deck", "printings"])
def test_fields_chips_and_buttons_of_a_row_share_one_height(browser, key: str) -> None:  # noqa: F811
    tall = "() => [...document.querySelectorAll('.toolbar input, .toolbar .chips button, .toolbar > button')].filter(e => e.getClientRects().length).map(e => Math.round(e.getBoundingClientRect().height))"
    for text in (1, 2):
        got = _one(browser, key, tall, text=text, display=WIDE)
        assert len(set(got)) == 1 and got[0] >= 44, (text, got)


def test_the_gap_before_a_chips_count_grows_with_the_text(browser) -> None:  # noqa: F811
    gap = """() => { const b = [...document.querySelectorAll('#tabs button')].find(e => e.children.length), c = b.lastElementChild;
      return [parseFloat(getComputedStyle(c).marginLeft) || 0, parseFloat(getComputedStyle(c).fontSize)]; }"""
    one, two = (_one(browser, "compare", gap, text=text)[0] for text in (1, 2))
    assert one > 0 and two == pytest.approx(2 * one, rel=0.1)


@pytest.mark.parametrize("text", [1, 2])
def test_the_close_button_stays_off_the_picture(browser, text: int) -> None:  # noqa: F811
    ctx, _, inner = _card(browser, "deck-detail", text=text)
    x, pic = inner.locator("#close").evaluate(BOX), inner.locator("#dimg").evaluate(BOX)
    ctx.close()
    assert x[3] <= pic[1]


def test_a_tag_on_its_own_line_starts_where_the_name_does(browser) -> None:  # noqa: F811
    left = """() => [...document.querySelectorAll('.name .pill')].filter(e => e.getClientRects().length).flatMap(e => { const n = e.closest('.name'),
      g = document.createRange(), a = n.firstChild; g.selectNodeContents(a); const q = g.getClientRects()[0], p = e.getBoundingClientRect();
      return p.top >= q.bottom - 2 ? [Math.round(p.left - n.getBoundingClientRect().left)] : []; })"""
    seen = []
    for key in ("picker", "scan"):
        for text in (1, 2):
            seen += _one(browser, key, left, text=text)
    assert seen and set(seen) == {0}, seen


def test_a_lists_counts_stand_in_one_place(browser) -> None:  # noqa: F811
    look = "() => [...document.querySelectorAll('.row > .qty')].map(e => { const r = e.parentElement; return [r.classList.contains('wordy'), getComputedStyle(e).gridColumnStart, getComputedStyle(e).gridRowStart]; })"

    def change(sc: dict) -> None:
        sc["items"][0]["name"] = "Asmoranomardicadaistinaculdacar"

    for text in (1, 2):
        got = _one(browser, "scan", look, text=text, change=change)
        assert len(got) > 1 and len({tuple(g) for g in got}) == 1, (text, got)


@pytest.mark.parametrize(
    ("key", "small", "big"), [("waiting-confirm", 22, 2.3), ("proposal-also", 22, 2.3), ("stats", 18, 1.35)]
)
def test_a_lists_numbers_have_room_inside_the_box(browser, key: str, small: int, big: float) -> None:  # noqa: F811
    look = "() => { const e = document.querySelector('ol, ul.steps'), s = getComputedStyle(e); return [parseFloat(s.paddingLeft), parseFloat(s.fontSize)]; }"
    for text in (1, 2):
        pad, size = _one(browser, key, look, text=text)
        assert pad >= small and (text == 1 or pad >= big * size), (text, pad, size)


@pytest.mark.parametrize("key", [k for k in C.CARDS if k not in ("deck-detail-long",)])
def test_a_cards_intro_takes_two_lines_at_most_on_a_phone(browser, key: str) -> None:  # noqa: F811
    lines = "() => { const e = document.querySelector('#summary'); return e.getClientRects().length ? Math.round(e.getBoundingClientRect().height / parseFloat(getComputedStyle(e).lineHeight)) : 0; }"

    def change(sc: dict) -> None:
        if key == "stats":
            sc["stats"]["commanders"] = ["Aesi, Tyrant of Gyre Strait"]

    assert _one(browser, key, lines, change=change) <= 2


@pytest.mark.parametrize("key", ["decklist", "search"])
def test_a_decks_buttons_keep_clear_of_its_facts(browser, key: str) -> None:  # noqa: F811
    gap = """() => [...document.querySelectorAll('.row.deck')].flatMap(r => { const b = [...r.querySelectorAll('button, a.link')].filter(e => e.getClientRects().length)[0];
      if (!b) return []; const top = b.getBoundingClientRect().top;
      const over = [...r.querySelectorAll('.sub, .name')].map(e => e.getBoundingClientRect()).filter(q => q.bottom <= top + 1 && q.height); return over.length ? [top - Math.max(...over.map(q => q.bottom))] : []; })"""
    got = _one(browser, key, gap)
    assert got and min(got) >= 5.5, got


@pytest.mark.parametrize(("display", "text"), [(FOLD, 1), (WIDE, 1), (PHONE, 2)])
def test_rules_text_never_ends_a_paragraph_on_one_word(browser, display: M.Display, text: int) -> None:  # noqa: F811
    ctx, page, inner = _card(browser, "deck-detail", display=display, text=text)
    seen = []
    for width in range(320, display.width + 1, 24):
        page.evaluate("w => { document.getElementById('f').style.width = w + 'px'; }", width)
        inner.evaluate("t => { document.getElementById('dtext').textContent = t; }", RULES)
        for _ in range(4):
            frame(inner)
        seen += inner.evaluate(LAST, "#dtext")
        assert inner.evaluate("() => document.getElementById('dtext').textContent.split('\\n').length") == 3
    ctx.close()
    assert seen == []


@pytest.mark.parametrize("key", ["deck-detail", "printings-chosen"])
def test_an_opened_cards_buttons_end_with_the_picture_on_wide_screens(browser, key: str) -> None:  # noqa: F811
    look = """() => { const b = document.querySelector('#detail .body').getBoundingClientRect();
      const a = document.querySelector('#detail .body .actions').lastElementChild.getBoundingClientRect(); return b.bottom - a.bottom; }"""
    assert abs(_one(browser, key, look, display=WIDE)) <= 1


def test_a_printings_finishes_are_said_in_the_chips_words(browser) -> None:  # noqa: F811
    ctx, _, inner = _card(browser, "printings-chosen")
    said = inner.locator("#detail").inner_text().replace("\xa0", " ")
    names = " ".join(
        inner.evaluate("() => [...document.querySelectorAll('.tile')].map(e => e.ariaLabel || '')")
    )
    ctx.close()
    assert "nonfoil" not in said + names and "Normal" in said.replace("\u2060", "")


def test_the_big_picture_has_one_size_and_side(browser) -> None:  # noqa: F811
    look = "() => { const e = document.querySelector('#detail :is(img, .ph).big'), b = e.getBoundingClientRect(), p = e.closest('.body').getBoundingClientRect(); return [Math.round(b.left - p.left), Math.round(b.width), Math.round(p.width)]; }"
    for key in ("deck-detail", "printings-chosen", "picker-detail"):
        for d, text in [(d, text) for d in M.DISPLAYS for text in (1, 2)]:
            left, width, room = _one(browser, key, look, display=d, text=text)
            assert width <= 400 and (left == 0 or abs(2 * left + width - room) <= 1), (
                key,
                d.key,
                left,
                width,
            )
            assert width == min(400, room), (key, d.key, text, width, room)


def test_the_way_back_keeps_round_ends_at_double_text(browser) -> None:  # noqa: F811
    look = "() => { const e = document.querySelector('#back'), b = e.getBoundingClientRect(), s = getComputedStyle(e), t = document.createRange(); t.selectNodeContents(e); const q = t.getBoundingClientRect(); return [parseFloat(s.borderTopLeftRadius), b.height, parseFloat(s.fontSize), q.top - b.top]; }"
    radius, tall, size, room = _one(browser, "picker-detail", look, text=2)
    assert radius >= 1.5 * size and room >= 0.25 * size, (radius, tall, size, room)


def test_a_note_in_the_order_to_apply_is_no_box(browser) -> None:  # noqa: F811
    look = "() => [...document.querySelectorAll('ol .why')].map(e => { const s = getComputedStyle(e); return [s.borderTopWidth, s.paddingLeft, s.backgroundColor]; })"

    def change(sc: dict) -> None:
        for row in sc.get("waiting") or []:
            row["link_note"] = "Follows #1."
            row.update(status="held", status_text="Someone changed the deck.")

    for key in ("waiting-confirm", "proposal-also"):
        got = _one(browser, key, look, change=change)
        assert got and {tuple(g) for g in got} == {("0px", "0px", "rgba(0, 0, 0, 0)")}, (key, got)


def test_a_proposal_rows_words_stand_beside_the_middle_of_its_picture(browser) -> None:  # noqa: F811
    look = """() => [...document.querySelectorAll('.changes li')].filter(l => l.querySelector('.pic')).flatMap(l => { const p = l.querySelector('.pic').getBoundingClientRect();
      const w = [...l.querySelectorAll('.act, .name, .sub, .qty')].map(e => e.getBoundingClientRect()).filter(q => q.height > 0 && q.left >= p.right);
      const top = Math.min(...w.map(q => q.top)), end = Math.max(...w.map(q => q.bottom));
      return [Math.round((top + end) / 2 - (p.top + p.bottom) / 2)]; })"""
    for width in (PHONE, FOLD):
        got = _one(browser, "proposal-rows", look, display=width)
        assert got and max(map(abs, got)) <= 2, got


def test_the_scan_card_has_one_name_for_a_miss(browser) -> None:  # noqa: F811
    said = _one(browser, "scan", FLAT)
    assert "4 cards, 1 not matched\n" in said and "The highlighted item was not matched" in said
    assert not any(word in said for word in ("not recognized", "needs a look", "unrecognized"))


@pytest.mark.parametrize("ago", ["15 min ago", "3 h ago", "2 d ago"])
def test_an_age_keeps_its_number_beside_its_unit(browser, ago: str) -> None:  # noqa: F811
    ctx, _, inner = _card(browser, "waiting")
    inner.evaluate("t => { document.querySelector('.sum').textContent = 'Proposed by Claude ' + t; }", ago)
    for _ in range(3):
        frame(inner)
    got = inner.locator(".sum").evaluate("e => e.textContent")
    ctx.close()
    assert ago.replace(" ", "\xa0", 1) in got


def test_a_waiting_changes_buttons_stay_at_the_right_with_full_padding(browser) -> None:  # noqa: F811
    look = "() => [...document.querySelectorAll('.wl li')].map(l => { const b = [...l.querySelectorAll('.btns :is(button, a)')], s = getComputedStyle(l); const r = l.getBoundingClientRect(); return [Math.round(r.right - parseFloat(s.paddingRight) - Math.max(...b.map(e => e.getBoundingClientRect().right))), Math.min(...b.map(e => parseFloat(getComputedStyle(e).paddingLeft)))]; })"
    for d in (PHONE, FOLD, WIDE):
        for text in (1, 2):
            got = _one(browser, "waiting", look, display=d, text=text)
            assert got and all(abs(gap) <= 1 and pad >= 16 for gap, pad in got), (d.key, text, got)


def test_a_charts_color_bars_all_have_one_length(browser) -> None:  # noqa: F811
    look = "() => [...document.querySelectorAll('#colours .meter')].map(e => { const b = e.getBoundingClientRect(); return [Math.round(b.left), Math.round(b.right)]; })"
    for d in (PHONE, FOLD, WIDE):
        for text in (1, 2):
            got = _one(browser, "stats", look, display=d, text=text)
            assert len(got) > 1 and len({tuple(g) for g in got}) == 1, (d.key, text, got)


def test_one_symbol_and_one_source_are_said_as_one(browser) -> None:  # noqa: F811
    def change(sc: dict) -> None:
        stats = sc["stats"]
        stats["color_pips"], stats["mana_sources"] = {"G": 1, "U": 2}, {"G": 1, "U": 2}

    said = _one(browser, "stats", FLAT, change=change)
    assert "1 symbol · 1 source" in said and "2 symbols · 2 sources" in said


def _paupers(sc: dict) -> None:
    both = {"format": "paupercommander", "format_label": "Pauper EDH"}
    for at in (sc, sc.get("stats"), sc.get("a"), sc.get("b"), *(sc.get("decks") or [])):
        if isinstance(at, dict):
            at.update(both)
            at.pop("format_name", None)


@pytest.mark.parametrize("key", ["deck", "stats", "compare", "decklist", "search"])
def test_a_format_reads_by_its_name(browser, key: str) -> None:  # noqa: F811
    case = _case(key, _paupers)
    if key == "deck":
        case[4]["deck"].update({"format": "paupercommander", "format_label": "Pauper EDH"})
    ctx, _, inner = R._show(browser, key, PHONE, 1, "", case)
    said = inner.evaluate(FLAT)
    ctx.close()
    assert "Pauper EDH" in said and "paupercommander" not in said


def test_a_date_reads_short_and_names_only_another_year(browser) -> None:  # noqa: F811
    ctx, _, inner = _card(browser, "account", plain=True)
    now, old = inner.evaluate(
        "() => [window.Bridge.day(new Date().getFullYear() + '-03-05T00:00'), window.Bridge.day('2019-03-05T00:00')]"
    )
    ctx.close()
    assert now == "Mar\xa05" and old == "Mar\xa05,\xa02019"


def test_no_card_scrolls_sideways_at_320_px_and_double_text(browser) -> None:  # noqa: F811
    for key in ("printings", "deck", "picker", "scan", "stats", "waiting"):
        ctx, page, inner = _card(browser, key, text=2)
        page.evaluate("() => { document.getElementById('f').style.width = '320px'; }")
        for _ in range(4):
            frame(inner)
        over = inner.evaluate("() => document.documentElement.scrollWidth - innerWidth")
        ctx.close()
        assert over <= 0, (key, over)


@pytest.mark.parametrize("text", [1, 2])
def test_the_tick_of_a_pick_without_pictures_covers_no_letter(browser, text: int) -> None:  # noqa: F811
    look = """() => { document.getElementById('card').classList.add('nopics'); const t = document.querySelector('.sugg .tile'); t.classList.add('picked');
      const g = document.createRange(), k = t.querySelector('.tick').getBoundingClientRect(); g.selectNodeContents(t.querySelector('.cap'));
      return [k.width, k.left - Math.max(...[...g.getClientRects()].map(q => q.right)), t.scrollWidth - t.clientWidth]; }"""
    wide, free, over = _one(browser, "picker", look, text=text)
    assert wide > 0 and free >= 0 and over <= 0, (wide, free, over)
