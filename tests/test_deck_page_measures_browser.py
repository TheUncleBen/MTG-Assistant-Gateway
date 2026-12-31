from __future__ import annotations

import copy

import pytest

from mtg_gateway import deckpage, mana
from mtg_gateway.mana import rules_html

from .test_deck_page_says_browser import _menu, _pick, go, server  # noqa: F401
from .test_deck_stats import card, deck
from .test_kept_deckpage_6_browser import WHOLE_WORDS
from .waits import open_page, poll, quiet, resize, settled

MIDS = """(sels) => sels.map(s => { const e = document.querySelector(s), g = document.createRange();
  g.selectNodeContents(e); const r = g.getBoundingClientRect(); return (r.top + r.bottom) / 2; })"""


def _viewer(page) -> None:
    _pick(page, _menu(page), "Open card")
    page.locator(".cardview.open .box").wait_for()
    settled(page)


def _printings(page) -> None:
    _pick(page, _menu(page), "Printings")
    page.locator(".printpick.open .pptile").first.wait_for()
    settled(page)


def test_every_row_of_the_odds_is_in_view_at_double_text(go) -> None:  # noqa: F811
    page = go(big=True)
    hidden = page.locator(".odds .qtyscroll").evaluate("e => e.scrollHeight - e.clientHeight")
    assert hidden <= 1


@pytest.mark.parametrize("view", ["text", "table"])
def test_a_phone_shows_the_set_and_the_price_of_every_row(go, view: str) -> None:  # noqa: F811
    page = go(f"/decks/42?view={view}", 360)
    counts = page.evaluate(
        "() => ['.row', '.row > .set', '.row > .price'].map(s =>"
        " [...document.querySelectorAll('.deckview ' + s)].filter(e => e.offsetWidth > 0).length)"
    )
    assert counts[0] and len(set(counts)) == 1, counts


def test_the_sets_of_a_stack_end_on_one_line_at_double_text(go) -> None:  # noqa: F811
    page = go(width=673, big=True)
    ends = page.evaluate(
        "() => [...document.querySelectorAll('.deckview .stack')].map(s => [...new Set("
        "[...s.querySelectorAll('.row > .set')].map(e => Math.round(e.getBoundingClientRect().right)))])"
    )
    assert ends and all(max(e) - min(e) <= 1 for e in ends if e), ends


def test_the_viewers_steppers_have_the_edge_of_every_control(go) -> None:  # noqa: F811
    page = go()
    _viewer(page)
    edge, wanted = page.evaluate(
        """() => { const p = document.createElement('i'); p.style.color = 'var(--control-border)';
          document.body.append(p); const want = getComputedStyle(p).color; p.remove();
          const step = document.querySelector('.cardview .qtyctl button');
          return [getComputedStyle(step).borderTopColor, want]; }"""
    )
    assert edge == wanted


def test_the_etched_mark_of_the_viewer_is_no_strip_at_double_text(go) -> None:  # noqa: F811
    page = go(big=True)
    page.evaluate(
        "() => window.MtgCardView.open({name: 'Sol Ring', finish: 'Etched', links: [], text: 'Known.'})"
    )
    mark = page.locator(".cardview.open .pv-marks .finish").first
    mark.wait_for()
    settled(page)
    box = mark.bounding_box()
    assert box and box["width"] >= 0.9 * box["height"], box


def test_a_long_card_menu_shows_that_it_goes_on(go) -> None:  # noqa: F811
    page = go(width=360)
    resize(page, {"width": 360, "height": 520})
    menu = _menu(page)
    settled(page)
    assert menu.evaluate(
        "m => [m, ...m.querySelectorAll('*')].some(e => e.classList.contains('more-end')"
        " && e.scrollHeight > e.clientHeight + 1 && getComputedStyle(e, '::after').content !== 'none')"
    )


def test_finish_shows_its_choices_inside_the_menu(go) -> None:  # noqa: F811
    page = go(width=1280)
    resize(page, {"width": 1280, "height": 620})
    menu = _menu(page)
    _pick(page, menu, "Finish")
    settled(page)
    inside = menu.evaluate(
        """m => { const b = m.getBoundingClientRect(), s = m.querySelector('.finsub').getBoundingClientRect();
          return s.height > 0 && s.top >= b.top - 1 && s.top + 44 <= b.bottom; }"""
    )
    assert inside


def test_a_card_menus_name_stands_level_with_its_number(go) -> None:  # noqa: F811
    page = go()
    _menu(page)
    settled(page)
    name, count = page.evaluate(MIDS, [".ctxmenu .headrow .head", ".ctxmenu .headrow .qtyrow .n"])
    assert abs(name - count) <= 2, (name, count)


def test_two_long_categories_stand_apart_in_the_move_to_list(go) -> None:  # noqa: F811
    page = go(width=360, big=True)
    menu = _menu(page)
    _pick(page, menu, "Move to")
    room = menu.evaluate(
        """m => { const b = [...m.querySelectorAll('.sub button')][0], t = b.lastChild;
          b.append(' with a name that needs several lines to be read'); const g = document.createRange();
          g.selectNodeContents(b); const r = g.getBoundingClientRect(), o = b.getBoundingClientRect();
          return Math.min(r.top - o.top, o.bottom - r.bottom); }"""
    )
    assert room >= 5
    assert page.evaluate(WHOLE_WORDS, ".ctxmenu .sub button") == []


def test_the_view_box_keeps_its_fields_inside_at_double_text(go) -> None:  # noqa: F811
    page = go(width=360, big=True)
    page.locator(".toolbar .viewbtn").click()
    page.locator(".viewsheet").first.wait_for()
    settled(page)
    out = page.evaluate(
        "() => [...document.querySelectorAll('.viewsheet .vrow *')].filter(e => { const r ="
        " e.getBoundingClientRect(); return r.width && (r.right > innerWidth + 1 || r.left < -1); }).length"
    )
    assert out == 0


def test_the_printings_box_is_even_at_double_text(go) -> None:  # noqa: F811
    page = go(width=360, big=True)
    _printings(page)
    page.locator(".ppfiltbtn").click()
    settled(page)
    assert page.evaluate(WHOLE_WORDS, ".printpick .ppfilters .msel-btn") == []


def test_the_long_switch_of_printings_has_a_line_of_its_own(go) -> None:  # noqa: F811
    page = go(big=True)
    _printings(page)
    if page.locator(".ppfiltbtn").is_visible():
        page.locator(".ppfiltbtn").click()
        settled(page)
    height = page.locator(".printpick .ppall").evaluate("e => e.offsetHeight")
    assert height <= 100, height


def test_a_finish_tag_in_printings_looks_like_every_tag(go) -> None:  # noqa: F811
    page = go()
    _printings(page)
    height, edge = page.locator(".ppchip").first.evaluate(
        "e => [e.getBoundingClientRect().height, parseFloat(getComputedStyle(e).borderTopWidth)]"
    )
    assert height >= 23.5 and edge == 0


def test_an_error_in_printings_has_the_colour_of_an_error(go) -> None:  # noqa: F811
    page = go()
    page.route(
        "**/scan/api/p*?*",
        lambda r: r.fulfill(status=503, json={"error": "unavailable", "message": "Resting."}),
    )
    _pick(page, _menu(page), "Printings")
    box = page.locator(".printpick .ppstatus.notice.error")
    box.wait_for()
    wanted = page.evaluate(
        "() => { const p = document.createElement('p'); p.className = 'notice error';"
        " document.body.append(p);"
        " const c = getComputedStyle(p).color; p.remove(); return c; }"
    )
    assert box.evaluate("e => getComputedStyle(e).color") == wanted


def test_the_dots_of_the_colour_identity_stay_with_their_word(go) -> None:  # noqa: F811
    page = go(width=360, big=True)
    run = page.locator(".stats .ooi .pip-run")
    assert "identity" in run.first.inner_text() and run.first.locator(".pip").count() <= 1
    past = run.first.evaluate(
        "e => { for (const c of 'WUBRG') e.parentNode.insertBefore(Object.assign(document.createElement('i'),"
        " {className: 'pip pip-' + c}), e.nextSibling);"
        " return document.documentElement.scrollWidth - innerWidth; }"
    )
    assert past <= 0


@pytest.mark.parametrize("width", [900, 984, 1280])
def test_the_filters_of_printings_stand_open_at_normal_text(go, width: int) -> None:  # noqa: F811
    page = go(width=width)
    _printings(page)
    assert page.locator(".printpick .ppfilters").is_visible()
    assert not page.locator(".printpick .ppfiltbtn").is_visible()


@pytest.mark.parametrize("width", [673, 720, 834, 884, 984, 1000, 1100])
def test_the_buttons_of_the_banner_end_at_one_edge_at_double_text(go, width: int) -> None:  # noqa: F811
    page = go(width=width, big=True)
    ends = page.evaluate(
        "() => ['.banner .controls .primary', '.banner .social'].map(s => { const k ="
        " [...document.querySelector(s).children].filter(e => e.offsetWidth);"
        " return Math.max(...k.map(e => e.getBoundingClientRect().right)); })"
    )
    assert abs(ends[0] - ends[1]) <= 2, ends


def test_a_comparisons_count_stays_with_its_heading(go) -> None:  # noqa: F811
    page = go("/decks/42/compare?with=50", 600, big=True)
    gaps = page.evaluate(
        """() => [...document.querySelectorAll('.cmp-h')].filter(h => h.querySelector('.n')).map(h => {
          const n = h.querySelector('.n').getBoundingClientRect(), g = document.createRange();
          const t = document.createTreeWalker(h, NodeFilter.SHOW_TEXT); let last = null, x;
          while ((x = t.nextNode())) if (!x.parentElement.closest('.n') && x.nodeValue.trim()) last = x;
          const end = last.nodeValue.trimEnd().length;
          g.setStart(last, end - 1); g.setEnd(last, end);
          const r = g.getBoundingClientRect(); return [n.left - r.right, Math.abs(n.bottom - r.bottom)]; })"""
    )
    assert gaps and all(gap <= 24 and level <= 8 for gap, level in gaps), gaps
    assert "No card has a different count." not in page.locator("main").inner_text()


def test_the_letter_of_a_listed_deck_stays_off_the_colour_bar(go) -> None:  # noqa: F811
    page = go("/decks/42?view=text")
    open_page(page, page.url.split("/decks/")[0] + "/decks?view=list")
    feet = page.evaluate(
        """() => [...document.querySelectorAll('ul.decklist.list .deck:not(.pkg) .thumb')].map(t => {
          t.classList.add('noart'); const i = t.querySelector('.ini').getBoundingClientRect();
          return t.getBoundingClientRect().bottom - i.bottom; })"""
    )
    assert feet and min(feet) >= 14, feet


def test_the_quick_add_box_is_level_and_airy(go) -> None:  # noqa: F811
    page = go()
    page.locator("#quick").fill("Sol Ring")
    page.locator("#quick").press("Enter")
    page.locator(".mtgbox .apfields").wait_for()
    settled(page)
    off, change = page.evaluate(
        """() => { const s = document.querySelector('.mtgbox .apfields .ui-step');
          const m = e => { const r = e.getBoundingClientRect(); return (r.top + r.bottom) / 2; };
          let p = s.parentElement; while (!/Copies/.test(p.textContent)) p = p.parentElement;
          const l = [...p.querySelectorAll('*')].find(e => e.textContent.trim() === 'Copies');
          const change = document.querySelector('.apprint .chg');
          return [Math.abs(m(l) - m(s)), getComputedStyle(change).color]; }"""
    )
    assert off <= 2
    assert change != "rgb(250, 137, 13)"


def test_the_note_of_the_delete_category_box_stands_apart(go) -> None:  # noqa: F811
    page = go()
    page.locator(".deckview .stack[data-group='Ramp'] .stackhead .kebab").click()
    page.locator(".ctxmenu [role=menuitem]", has_text="Delete").click()
    page.locator(".mtgbox-scrim .mtgbox .body .field").first.wait_for()
    gap = page.evaluate(
        "() => { const f = document.querySelector('.mtgbox-scrim .mtgbox .body .field + p');"
        " return f.getBoundingClientRect().top - f.previousElementSibling.getBoundingClientRect().bottom; }"
    )
    assert gap >= 8


def test_two_printings_of_one_card_can_be_told_apart_in_the_cover_list(go, server) -> None:  # noqa: F811
    deck = server.ark.decks[64] = copy.deepcopy(server.ark.decks[42])
    deck["id"] = 64
    row = next(r for r in deck["cards"] if r["card"]["oracleCard"]["name"] == "Sol Ring")
    row["card"]["uid"] = "11111111-1111-4111-8111-111111111111"
    twin = copy.deepcopy(row)
    twin["card"]["uid"] = "22222222-2222-4222-8222-222222222222"
    twin["id"] = 990064
    twin["card"]["id"] = 990065
    twin["card"]["collectorNumber"] = "999"
    deck["cards"].append(twin)
    page = go("/decks/64/settings")
    rows = [t for t in page.locator("#cover_pick option").all_text_contents() if t.startswith("Sol Ring")]
    assert len(rows) >= 2 and len(set(rows)) == len(rows), rows


def test_a_name_breaks_only_after_its_marks() -> None:
    tile = deckpage.deck_list_html([{"id": 7, "name": "A deck", "owner": "Keeper_of_Keys"}], show_owner=True)
    assert "Keeper_<wbr>of_<wbr>Keys" in tile


def test_marks_stay_with_the_symbols_they_follow() -> None:
    text = mana.rules_html("{1}, {T}: Add {G}. (Pay {2})")
    assert text.count("pip-run") == 4 and "</i>.</span>" in text and "</i>)</span>" in text


@pytest.mark.parametrize("name", ["alice", "a" * 63])
def test_a_comments_menu_stands_beside_the_name_and_the_page_stays_in_its_width(go, name: str) -> None:  # noqa: F811
    page = go(width=320, big=True)
    over, below = page.evaluate(
        """name => { const box = document.querySelector('.comments') || document.querySelector('main');
          box.classList.add('comments');
          box.insertAdjacentHTML('beforeend', `<div class="cmt probe"><div class="who"><b>${name}</b>
            <span>2 days ago</span><button class="kebab" type="button">x</button></div></div>`);
          const who = document.querySelector('.probe .who');
          const b = who.querySelector('b').getClientRects()[0];
          const k = who.querySelector('.kebab').getBoundingClientRect();
          return [document.documentElement.scrollWidth - innerWidth, k.top - b.bottom]; }""",
        name,
    )
    assert over <= 0 and below < 0, (over, below)


def test_the_filters_of_printings_are_found_above_the_list_at_double_text(go) -> None:  # noqa: F811
    page = go(big=True)
    resize(page, {"width": 1280, "height": 1050})
    _printings(page)
    filters, count = page.locator(".printpick .ppfilters"), page.locator(".printpick .ppcount")
    assert filters.bounding_box()["y"] < count.bounding_box()["y"]
    resize(page, {"width": 1280, "height": 720})
    button = page.locator(".printpick .ppfiltbtn")
    assert button.is_visible() and not filters.is_visible()
    button.click()
    settled(page)
    assert filters.bounding_box()["y"] < count.bounding_box()["y"]


def test_the_preview_stays_when_the_pointer_leaves_the_list(go) -> None:  # noqa: F811
    page = go()
    page.evaluate(
        "() => window.MtgPrintPick.open({name: 'Sol Ring', set: 'ZZZ', number: '1', onPick: () => {}})"
    )
    page.locator(".printpick.open .pptile").first.wait_for()
    settled(page)
    page.locator(".printpick .pptile").first.hover()
    page.locator(".printpick .ppuse").wait_for()
    page.locator(".printpick .pphead h2").hover()
    settled(page)
    assert page.locator(".printpick .ppuse").count() == 1


@pytest.mark.parametrize(
    ("width", "height", "big"),
    [
        (900, 640, False),
        (1000, 640, False),
        (1200, 640, False),
        (1280, 600, False),
        (900, 600, True),
        (984, 600, True),
        (900, 640, True),
        (1280, 640, True),
    ],
)
def test_use_this_printing_is_in_sight_in_a_low_window(go, width: int, height: int, big: bool) -> None:  # noqa: F811
    page = go(width=width, big=big)
    resize(page, {"width": width, "height": height})
    _printings(page)
    use, shown = (
        page.locator(".printpick .ppuse").bounding_box(),
        page.locator(".printpick .ppbox").bounding_box(),
    )
    assert use["y"] + use["height"] <= shown["y"] + shown["height"], (use, shown)
    count, first = (
        page.locator(".printpick .ppcount").bounding_box(),
        page.locator(".printpick .ppscroll").bounding_box(),
    )
    assert count["y"] + count["height"] <= first["y"] + 1, (count, first)
    assert count["y"] < shown["y"] + shown["height"] - 40, (count, shown)


@pytest.mark.parametrize(("width", "height"), [(900, 640), (1280, 640), (1280, 720)])
def test_an_error_in_printings_is_in_sight_in_a_low_window(go, width: int, height: int) -> None:  # noqa: F811
    page = go(width=width, big=True)
    resize(page, {"width": width, "height": height})
    _printings(page)
    page.route("**/collection/**", lambda r: r.abort())
    page.locator(".printpick [data-scope=mine]").click()
    note = page.locator(".printpick .ppstatus.notice")
    note.wait_for()
    settled(page)
    spot, shown = note.bounding_box(), page.locator(".printpick .ppbox").bounding_box()
    assert spot["y"] < shown["y"] + shown["height"] - 100, (spot, shown)
    use = page.locator(".printpick .ppuse").bounding_box()
    assert use["x"] >= spot["x"] + spot["width"], (use, spot)
    poll(page, lambda: _in_sight(page))


def _in_sight(page) -> bool:
    use, shown = (page.locator(f".printpick .{c}").bounding_box() for c in ("ppuse", "ppbox"))
    return use["y"] + use["height"] <= shown["y"] + shown["height"]


LONG_COUNT = "Showing 175 of 412 printings. 12 digital-only or preview printings hidden."
BOTH_SHOWN = " The card's current and picked printings are shown too."


@pytest.mark.parametrize("words", ["9 of 28 printings match.", LONG_COUNT, LONG_COUNT + BOTH_SHOWN])
@pytest.mark.parametrize(("width", "height"), [(900, 640), (1280, 640), (900, 720), (1280, 720)])
def test_a_long_count_leaves_use_this_printing_in_sight(go, width: int, height: int, words: str) -> None:  # noqa: F811
    page = go(width=width, big=True)
    resize(page, {"width": width, "height": height})
    _printings(page)
    status = page.locator(".printpick .ppstatus")
    status.evaluate("(e, words) => { e.textContent = words; }", words)
    settled(page)
    poll(page, lambda: _in_sight(page))
    use, count, tiles = (
        page.locator(f".printpick .{c}").bounding_box() for c in ("ppuse", "ppcount", "ppscroll")
    )
    assert count["x"] + count["width"] <= use["x"] and count["y"] + count["height"] <= tiles["y"], (
        count,
        tiles,
    )


def test_an_error_without_a_preview_takes_the_whole_width_of_printings(go) -> None:  # noqa: F811
    page = go(width=1280, big=True)
    resize(page, {"width": 1280, "height": 720})
    refused = {"ok": False, "error": "unavailable", "message": "Scryfall is resting."}
    page.route("**/scan/api/prints?*", lambda r: r.fulfill(status=400, json=refused))
    _pick(page, _menu(page), "Printings")
    page.locator(".printpick .ppcount .notice").wait_for()
    settled(page)
    count, box = (page.locator(f".printpick .{c}").bounding_box() for c in ("ppcount", "ppbox"))
    assert count["width"] >= box["width"] * 0.9, (count, box)


@pytest.mark.parametrize("width", [320, 360])
def test_a_card_name_in_the_table_keeps_its_words_whole_at_double_text(go, width: int) -> None:  # noqa: F811
    page = go("/decks/42?view=table", width=width, big=True)
    broken = page.evaluate(
        """() => [...document.querySelectorAll('.deckview .row .name')].flatMap(n => {
          const t = n.firstChild, out = [];
          for (const m of t.data.matchAll(/[A-Za-z']{4,}/g)) {
            const g = document.createRange(); g.setStart(t, m.index); g.setEnd(t, m.index + m[0].length);
            const c = [...g.getClientRects()];
            if (c.length > 1 && c.at(-1).top - c[0].top > 2) out.push(m[0]); }
          return out; })"""
    )
    assert broken == []


def test_a_type_in_the_table_keeps_its_words_whole_at_double_text(go) -> None:  # noqa: F811
    page = go("/decks/42?view=table", width=320, big=True)
    broken = page.evaluate(
        """() => [...document.querySelectorAll('.deckview .row .ty')].filter(e => e.firstChild).flatMap(e => {
          const t = e.firstChild, out = [];
          for (const m of (t.data || '').matchAll(/[A-Za-z]{4,}/g)) {
            const g = document.createRange(); g.setStart(t, m.index); g.setEnd(t, m.index + m[0].length);
            const c = [...g.getClientRects()];
            if (c.length > 1 && c.at(-1).top - c[0].top > 2) out.push(m[0]); }
          return out; })"""
    )
    assert broken == []


@pytest.mark.parametrize("width", [320, 340, 360])
def test_a_long_price_in_the_table_stands_clear_of_set_and_type_at_double_text(go, width: int) -> None:  # noqa: F811
    page = go("/decks/42?view=table", width=width, big=True)
    met = page.evaluate(
        """() => { const rows = [...document.querySelectorAll('.deckview ul.rows > .row')];
          rows.forEach(r => { const p = r.querySelector('.price'); if (p) p.textContent = '$1,234.56'; });
          const text = e => { const g = document.createRange(); g.selectNodeContents(e);
            return [...g.getClientRects()].filter(c => c.width > 1); };
          return rows.flatMap(r => ['.set', '.ty'].filter(k => r.querySelector(k) && r.querySelector('.price')
            && text(r.querySelector('.price')).some(a => text(r.querySelector(k)).some(b =>
              a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 3
              && b.top < a.bottom - 3)))); }"""
    )
    assert met == []


@pytest.mark.parametrize("cards", [[], [{"name": "Opt"}]])
def test_only_the_first_identity_dot_is_tied_to_its_word(cards: list) -> None:
    line = deckpage._identity_html(
        deck([card("Opt")]),
        {"out_of_identity": {"identity": list("WUBRG"), "cards": cards, "pips": {"U": 1}}},
    )
    tied, rest = line.split("<span class='pip-run'>", 1)[1].split("</span>", 1)
    assert "identity" in tied and tied.count("<i ") == 1 and rest.count("<i ") == 4


def test_a_brewers_cost_leaves_the_name_its_line_at_double_text(go) -> None:  # noqa: F811
    page = go("/decks/42?view=brewer", width=412, big=True)
    beside = page.evaluate(
        """() => [...document.querySelectorAll('.row.brew .n')]
          .filter(n => n.querySelector('.mc > *')).map(n => {
            const name = n.querySelector('.name'), a = name.getBoundingClientRect();
            const m = n.querySelector('.mc').getBoundingClientRect();
            const g = document.createRange(); g.selectNodeContents(name);
            const lines = new Set([...g.getClientRects()].map(c => Math.round(c.top))).size;
            return m.top >= a.bottom - 1 || (m.left >= a.right - 1 && lines === 1); })"""
    )
    assert beside and all(beside), beside


@pytest.mark.parametrize("width", [344, 360, 390])
def test_a_brewers_name_starts_beside_its_number_at_double_text(go, width: int) -> None:  # noqa: F811
    page = go("/decks/42?view=brewer", width=width, big=True)
    name = page.locator(".deckview .row.brew .name", has_text="Aesi, Tyrant of Gyre Strait")
    lines = name.evaluate(
        """e => { const g = document.createRange(); g.selectNodeContents(e);
          return new Set([...g.getClientRects()].map(c => Math.round(c.top))).size; }"""
    )
    room = page.locator(".deckview .row.brew .bd").first.bounding_box()["width"]
    assert lines == 2 and name.bounding_box()["width"] >= 0.7 * room, (lines, name.bounding_box(), room)


def test_a_number_and_its_dash_stay_with_their_mana() -> None:
    assert "Suspend <span class='pip-run'>2—<i" in rules_html("Suspend 2—{G} (Rather than cast this)")
    assert "Suspend <span class='pip-run'>X—<i" in rules_html("Suspend X—{X}{U}")
    assert rules_html("Choose one —\n{G}: Draw").startswith("Choose one —\n")


@pytest.mark.parametrize("width", [900, 1280])
def test_an_old_answer_leaves_use_this_printing_in_sight(go, width: int) -> None:  # noqa: F811
    page = go(width=width, big=True)
    resize(page, {"width": width, "height": 640})
    _printings(page)
    page.evaluate(
        """() => { const line = document.querySelector('.printpick .ppasof');
          line.textContent = 'As of Dec 20, 2026. Scryfall can\\'t be reached.'; line.hidden = false; }"""
    )
    settled(page)
    poll(page, lambda: _in_sight(page))
    use = page.locator(".printpick .ppuse").bounding_box()
    line = page.locator(".printpick .ppasof").bounding_box()
    assert line["x"] + line["width"] <= use["x"], (line, use)


def test_a_low_window_keeps_the_count_across_the_box_at_normal_text(go) -> None:  # noqa: F811
    page = go(width=900)
    resize(page, {"width": 900, "height": 640})
    _printings(page)
    count, preview = (page.locator(f".printpick .{c}").bounding_box() for c in ("ppcount", "pppreview"))
    assert preview["y"] >= count["y"] + count["height"], (count, preview)
    assert count["x"] + count["width"] >= preview["x"] + preview["width"] - 1, (count, preview)


@pytest.mark.parametrize("view", ["table", "brewer"])
@pytest.mark.parametrize("width", [320, 360])
def test_a_long_cost_and_every_word_stay_in_the_row_at_double_text(go, view: str, width: int) -> None:  # noqa: F811
    page = go(f"/decks/42?view={view}", width=width, big=True)
    page.evaluate(
        """() => { document.querySelectorAll('.deckview .row .mc .mana').forEach(m => {
          while (m.children.length && m.children.length < 8) 
              m.append(m.firstElementChild.cloneNode(true)); });
          document.querySelectorAll('.deckview .row .name').forEach(n => {
            const d = document.createElement('i'); d.className = 'odot'; 
              d.title = 'dot'; n.before(d); }); }"""
    )
    quiet(page)
    seen = page.evaluate(
        """() => { const out = [];
          for (const r of document.querySelectorAll('.deckview .row')) {
            const edge = r.getBoundingClientRect().right + 1, name = r.querySelector('.name');
            for (const p of r.querySelectorAll('.mc .pip')) if (p.getBoundingClientRect().right > edge)
              out.push('cost of ' + name.textContent);
            const t = name.firstChild;
            for (const m of t.data.matchAll(/[A-Za-z']{4,}/g)) {
              const g = document.createRange(); g.setStart(t, m.index); g.setEnd(t, m.index + m[0].length);
              const c = [...g.getClientRects()], wide = c.reduce((a, x) => a + x.width, 0);
              if (c.length > 1 && c.at(-1).top - c[0].top > 2
                && wide < name.parentElement.clientWidth) out.push(m[0]); } }
          return [...new Set(out)]; }"""
    )
    assert seen == []


@pytest.mark.parametrize("width", [320, 360])
def test_a_companion_mark_stands_clear_of_the_type_at_double_text(go, width: int) -> None:  # noqa: F811
    page = go("/decks/42?view=table", width=width, big=True)
    met = page.evaluate(
        """() => [...document.querySelectorAll('.deckview ul.rows > .row')].filter(r => {
          const m = document.createElement('span'); m.className = 'compmark'; m.textContent = 'Companion';
          r.querySelector('.n').after(m);
          const a = m.getBoundingClientRect();
          return [...r.querySelectorAll('.ty, .set, .price, .mv')].some(e => {
            const b = e.getBoundingClientRect();
            return b.width && a.left < b.right - 1 && b.left < a.right - 1
              && a.top < b.bottom - 2 && b.top < a.bottom - 2; });
        }).length"""
    )
    assert met == 0


def test_a_brewers_number_stands_on_the_names_first_line(go) -> None:  # noqa: F811
    page = go("/decks/42?view=brewer", width=360, big=True)
    row = page.locator(".deckview .row.brew", has_text="Aesi, Tyrant of Gyre Strait").first
    number, name = row.locator(".q").bounding_box(), row.locator(".name").bounding_box()
    assert abs(number["y"] - name["y"]) <= 12, (number, name)


def test_the_follow_button_keeps_follow_beside_the_name_before_any_script() -> None:
    d = deck([card("Opt")])
    d.owner, d.owner_id = "a_long_member_name", 7
    line = deckpage.social_html(d, own=False)
    assert "<span>Follow a_<wbr>long_<wbr>member_<wbr>name</span>" in line


@pytest.mark.parametrize("big", [False, True])
@pytest.mark.parametrize("width", [390, 1280])
def test_the_first_whole_card_of_a_scrolled_row_is_clear_of_the_fade(go, width: int, big: bool) -> None:  # noqa: F811
    page = go("/decks/42?view=scroll", width=width, big=big)
    row = page.locator(".deckview.scroll .cards", has=page.locator(".c:nth-child(12)")).first
    row.evaluate(
        "e => { const c = e.querySelectorAll('.c'); e.scrollLeft = c[1].offsetLeft - c[0].offsetLeft; }"
    )
    settled(page)
    gap, fade = row.evaluate(
        """e => { const r = e.getBoundingClientRect();
          const rem = parseFloat(getComputedStyle(document.documentElement).fontSize);
          const first = [...e.querySelectorAll('.c')]
            .map(c => c.getBoundingClientRect()).find(c => c.left >= r.left - 1);
          return [first.left - r.left, Math.min(2.5 * rem, 24)]; }"""
    )
    assert gap >= fade, (gap, fade)
