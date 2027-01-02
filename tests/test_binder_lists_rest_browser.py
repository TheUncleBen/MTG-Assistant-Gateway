from __future__ import annotations

import re
import time
from typing import Any

import pytest

from mtg_gateway import browse, cardsearch_view, companion_settings, deck_bulk, deckpage, lists_page, ui

from .test_binder_lists_pages_browser import LINE, _box, _box_of
from .test_binder_lists_search_browser import listed
from .test_look_points_browser import site, visit
from .waits import open_page, redrawn, reload_page, settled, sized

pytest.importorskip("playwright")

__all__ = ["listed", "site", "visit"]

INKS = """(e) => { const out = []; const w = document.createTreeWalker(e, NodeFilter.SHOW_TEXT);
  for (let t = w.nextNode(); t; t = w.nextNode()) { if (!t.textContent.trim()) continue;
    const g = document.createRange(); g.selectNodeContents(t);
    for (const r of g.getClientRects()) if (r.width > 1) 
      out.push({x: r.left, r: r.right, y: r.top, b: r.bottom}); }
  return out; }"""
LONGEST = """(name) => {
  const say = (sel, words) => document.querySelectorAll('.cardlist > .tr:not(.hd) ' + sel)
    .forEach((e) => { e.textContent = words; });
  say('.nmb', name); say('.set', 'PLST AFR-236'); say('.price', '$1,113.22 foil');
  document.querySelectorAll('.cardlist > .tr:not(.hd) .mana').forEach((e) => {
    const last = e.lastElementChild;
    while (last && e.children.length < 10) e.append(last.cloneNode(true)); }); }"""
FACTS = """() => [...document.querySelectorAll('.cardlist > .tr:not(.hd)')].map((row) => {
  const boxes = (sel) => [...row.querySelectorAll(sel)].filter((e) => e.checkVisibility())
    .flatMap((e) => [...e.getClientRects()]
      .map((r) => [e.className.toString(), r.left, r.top, r.right, r.bottom]));
  const words = (sel) => [...row.querySelectorAll(sel)].filter((e) => e.checkVisibility())
    .flatMap((e) => { const w = document.createTreeWalker(e, NodeFilter.SHOW_TEXT), out = [];
      for (let t = w.nextNode(); t; t = w.nextNode()) { const g = document.createRange();
        g.selectNodeContents(t);
        out.push(...[...g.getClientRects()].filter((r) => r.width > 1)
          .map((r) => [e.className.toString(), r.left, r.top, r.right, r.bottom])); }
      return out; });
  return { name: row.innerText.slice(0, 40), 
    parts: boxes('.pic, .mana > *, .kebab, .wbtn, .add')
      .concat(words('.nmb, .ty, .set, .rar, .price')),
    wide: row.scrollWidth - row.clientWidth }; })"""


@pytest.mark.parametrize(
    ("width", "text"),
    [(344, 1), (360, 1), (360, 2), (600, 2), (720, 1), (900, 1), (940, 1), (1024, 1), (1280, 1), (1280, 2)],
)
@pytest.mark.parametrize("size", ["m", "l"])
@pytest.mark.parametrize("name", ["", "Asmoranomardicadaistinaculdacar"])
def test_no_part_of_a_card_list_row_touches_another(
    visit, width: int, text: float, size: str, name: str
) -> None:
    page = visit("/cards?q=s&view=list", width, text, touch=width < 1280, size=size)
    if name:
        page.evaluate(LONGEST, name)
        redrawn(page)
    rows = page.evaluate(FACTS)
    assert len(rows) >= 5
    for row in rows:
        assert row["wide"] <= 1, row
        assert all(p[3] - p[1] >= 43.9 for p in row["parts"] if p[0].split()[0] in {"wbtn", "btn"}), row
        parts = row["parts"]
        for i, a in enumerate(parts):
            for b in parts[i + 1 :]:
                gap = max(b[1] - a[3], a[1] - b[3], b[2] - a[4], a[2] - b[4])
                assert gap >= 0, (width, text, row["name"], a, b)
        facts = [p for p in parts if p[0].split()[0] in {"ty", "set", "rar", "price"}]
        for a, b in zip(facts, facts[1:], strict=False):
            assert a[0] == b[0] or b[2] >= a[4] - 1 or b[1] - a[3] >= 6, (row["name"], a, b)


@pytest.mark.parametrize("width", [1280, 1920])
def test_the_headings_of_the_card_list_stand_over_their_columns(visit, width: int) -> None:
    page = visit("/cards?q=s&view=list", width, touch=False)
    left = "(es) => es.map((e) => Math.round(e.getBoundingClientRect().left))"
    heads = page.locator(".cardlist .hd .info > span").evaluate_all(left)
    for row in page.locator(".cardlist > .tr:not(.hd)").all():
        assert row.locator(".info > span").evaluate_all(left) == heads
        words = row.locator(".add > span")
        assert words.evaluate("(e) => e.getClientRects().length && e.offsetHeight < 30") is True


def test_a_card_without_a_price_or_a_type_says_so_cleanly() -> None:
    row = cardsearch_view.card_row_html(
        {"name": "Island", "set": "trk", "collector_number": "319", "power": "5", "toughness": "5"},
        can_add=True,
        reason="",
    )
    assert "<span class='ty'>5/5</span>" in row and "Not priced yet" in row


@pytest.mark.parametrize(("width", "text"), [(600, 1), (673, 1), (984, 2), (1280, 2), (1920, 2)])
def test_a_lone_profile_button_rides_beside_the_name(visit, width: int, text: float) -> None:
    page = visit("/users/alice", width, text, touch=width < 1280)
    who, button = _box(page.locator(".profile .who")), _box(page.locator(".profile .social > .btn").first)
    assert button["x"] >= who["x"] + who["w"] and abs(button["mid"] - who["mid"]) <= who["h"] / 2, (
        who,
        button,
    )


@pytest.mark.parametrize(("width", "text"), [(360, 1), (360, 2), (720, 2), (834, 2), (900, 2), (940, 2)])
def test_a_profile_button_below_the_name_takes_the_whole_line(visit, width: int, text: float) -> None:
    page = visit("/users/alice", width, text)
    who, button = _box(page.locator(".profile .who")), _box(page.locator(".profile .social > .btn").first)
    beside = button["x"] >= who["x"] + who["w"]
    assert beside or abs(button["w"] - _box(page.locator(".profile"))["w"]) <= 1, (who, button)


@pytest.mark.parametrize(
    ("over", "hint"),
    [
        ({"name": "zzz"}, "Try another name."),
        ({"name": "zzz", "commander": "Aesi"}, "Try another name or fewer filters."),
        ({"commander": "Aesi"}, "Try fewer filters."),
    ],
)
def test_the_owner_of_a_member_page_is_no_filter(over: dict[str, str], hint: str) -> None:
    query = {"name": "", "commander": "", "owner": "alice", "deck_format": None, "colors": ""} | over
    assert hint in browse.search_results_html({"decks": []}, query, view="grid", member=True)


def test_a_member_page_without_a_match_offers_no_view_or_size(visit) -> None:
    page = visit("/users/alice?name=zzzz", 1280, touch=False)
    assert page.locator(".ui-empty").count() == 1
    assert page.locator(".rbar :is(.cnt, .segc, .g.size):visible").count() == 0


@pytest.mark.parametrize(("width", "text"), [(360, 1), (360, 2), (600, 2), (720, 2), (1280, 1)])
def test_binder_labels_start_under_the_name(visit, width: int, text: float) -> None:
    page = visit("/binder?show=all", width, text, touch=width < 1280)
    seen = 0
    for row in page.locator(".bn-row").all():
        meta = row.locator(".meta > *:visible")
        if meta.count():
            seen += 1
            assert abs(_box(meta.first)["x"] - _box(row.locator(".nm"))["x"]) <= 1, row.inner_text()
            meta_box, row_box = _box(row.locator(".meta")), _box(row)
            assert row_box["y"] + row_box["h"] - meta_box["y"] - meta_box["h"] <= 12 * text
    assert seen


@pytest.mark.parametrize("text", [1, 2])
def test_the_menu_of_a_binder_tag_is_level_with_its_row_or_its_facts_on_a_phone(visit, text: float) -> None:
    page = visit("/lists/btags", 360, text)
    under = page.locator(".lp-tag > .tr.wide-word").count() > 0
    for row in page.locator(".lp-tag > .tr:not(.th)").all():
        menu = _box(row.locator(".act").first)["mid"]
        if not under:
            assert abs(menu - _box(row)["mid"]) <= 2, row.inner_text()
            continue
        lines = [(i["y"] + i["b"]) / 2 for i in row.locator(".title").evaluate(INKS)]
        assert abs(menu - lines[-1]) <= 3 * text, (row.inner_text(), menu, lines)


@pytest.mark.parametrize("text", [1, 2])
def test_the_colour_of_a_tag_grows_with_the_text(visit, text: float) -> None:
    page = visit("/lists/btags", 1280, text, touch=False)
    box = _box_of(page, "tag-box")
    colour, dot = _box(box.locator("input[type=color]")), _box(page.locator(".lp-swatch").first)
    assert colour["w"] >= 56 * text and dot["w"] >= 21.9 * text and colour["w"] >= colour["h"] * 0.8


@pytest.mark.parametrize("width", [600, 1280])
def test_the_dots_of_a_wide_card_tile_are_level_with_its_cost(visit, width: int) -> None:
    page = visit("/cards?q=s&view=grid", width, 2, touch=width < 1280)
    if width == 1280:
        page.evaluate("() => { document.documentElement.dataset.cardSize = 's'; }")
        redrawn(page)
    page.locator(".cardgrid .nm.wide-word").first.wait_for()
    settled(page)
    seen = 0
    for tile in page.locator(".cardgrid .cc").all():
        cost, dots = tile.locator(".mana"), tile.locator(".kebab")
        if not cost.count() or "wide-word" not in (tile.locator(".nm").get_attribute("class") or ""):
            continue
        symbols = cost.locator("> *").evaluate_all(
            "(es) => es.map((e) => Math.round(e.getBoundingClientRect().top))"
        )
        if not symbols:
            continue
        if len(symbols) <= 4:
            assert len(set(symbols)) == 1, symbols
        if len(symbols) <= 3:
            seen += 1
            assert abs(_box(cost)["mid"] - _box(dots)["mid"]) <= 2
    assert seen


@pytest.mark.parametrize(("width", "text"), [(360, 1), (600, 1), (1280, 1), (1280, 2)])
def test_add_cards_pairs_its_fields_and_keeps_its_notes_apart(visit, width: int, text: float) -> None:
    page = visit("/collection", width, text, touch=width < 1280)
    box = _box_of(page, "col-add")
    form = box.locator(".fl:visible").first
    assert abs(_box(form.locator("#addname-help"))["w"] - _box(form)["w"]) <= 1
    if width > 420:
        by_line: dict[int, int] = {}
        for field in form.locator("> .field:not(.span)").all():
            if field.is_visible():
                y = round(_box(field)["y"] / 4)
                by_line[y] = by_line.get(y, 0) + 1
        assert by_line and set(by_line.values()) == {2}, by_line
    for tick in form.locator(".check").all():
        assert float(tick.evaluate("(e) => parseFloat(getComputedStyle(e).marginBottom)")) >= 7


@pytest.mark.parametrize("text", [1, 2])
def test_the_import_box_names_its_paste_field_and_lines_up_its_file(visit, text: float) -> None:
    page = visit("/collection", 1280, text, touch=False)
    box = _box_of(page, "col-add")
    box.locator("[role=tab]").nth(1).click()
    settled(page)
    assert box.get_by_label("Or paste a list").is_visible()
    lines = [
        line["b"]
        for part in box.locator(".filepick > *").all()
        if part.is_visible()
        for line in part.evaluate(INKS)
    ]
    assert len(lines) >= 2 and max(lines[-2:]) - min(lines[-2:]) <= 2 * text, lines


def test_every_line_of_a_long_tag_stays_inside_its_pill(visit) -> None:
    page = visit("/collection?view=list", 360, 2)
    pills = page.evaluate(
        """(name) => { const form = document.querySelector('#col-add form, form'); const out = [];
      const pill = document.querySelector('.tagck'); const at = pill.cloneNode(true);
      at.querySelector('.t').textContent = name; const hold = document.createElement('div');
      hold.className = 'mtgbox'; hold.style.cssText = 'position:static;width:300px;display:block';
      hold.innerHTML = '<div class="body"><div class="tagline ticks"></div></div>';
      document.querySelector('main').append(hold); hold.querySelector('.ticks').append(at);
      const b = at.getBoundingClientRect(), r = Math.min(b.height / 2, b.width / 2,
        parseFloat(getComputedStyle(at).borderTopLeftRadius));
      const g = document.createRange(); g.selectNodeContents(at.querySelector('.t'));
      for (const l of g.getClientRects()) for (const x of [l.left, l.right])
        for (const y of [l.top + 6, l.bottom - 6]) {
        const cx = Math.max(b.left + r, Math.min(x, b.right - r));
        const cy = Math.max(b.top + r, Math.min(y, b.bottom - r));
        out.push(r - Math.hypot(x - cx, y - cy)); }
      return out; }""",
        "Trade binder for the big convention in the spring, second box from the left",
    )
    assert len(pills) >= 8 and min(pills) >= 0, pills


@pytest.mark.parametrize("picked", [1, 2])
@pytest.mark.parametrize("kind", ["alerts", "remove"])
def test_a_binder_box_speaks_of_one_card_or_of_many(visit, kind: str, picked: int) -> None:
    page = visit("/binder?show=all", 1280, touch=False)
    page.evaluate(
        "() => document.querySelectorAll('.bn-row').forEach((r) => {"
        " r.setAttribute('data-rids', '[1]');"
        " r.setAttribute('data-wid', r.getAttribute('data-wid') || 'w'); })"
    )
    page.locator(".bn-select").click()
    for i in range(picked):
        page.locator(".bn-row .chk input").nth(i).check()
    page.locator(f".ui-selbar [data-bulk={kind}], [data-bulk={kind}], [data-act={kind}]").first.evaluate(
        "(b) => b.click()"
    )
    settled(page)
    box = page.locator(f"#bn-{kind}, .mtgbox:visible").first
    words = box.inner_text()
    one = {"alerts": "Set alerts for this card", "remove": "It is removed from your binder"}[kind]
    many = {"alerts": "Set alerts for these cards", "remove": "They are removed from your binder"}[kind]
    assert (one in words, many in words) == ((True, False) if picked == 1 else (False, True)), words


@pytest.mark.parametrize(
    ("n", "title", "button"),
    [(1, "Remove the pin on “Opt”?", "Remove pin"), (2, "Remove all 2 pinned cards?", "Remove all 2")],
)
def test_removing_pins_counts_them(n: int, title: str, button: str) -> None:
    html = lists_page.pins_remove_all_box("t", n, {}, "Opt")
    assert title in html and button in html and ("Keep it" in html) is (n == 1)


def test_default_categories_offer_save_only_with_a_template() -> None:
    bare, full = (lists_page.defaults_box("t", names, {}) for names in ([], ["Ramp"]))
    assert (
        ">Save<" not in re.sub(r"<svg.*?</svg>", "", bare) and "Close" in bare and "/lists/templates" in bare
    )
    assert "Save" in full and "Cancel" in full
    assert companion_settings.TEMPLATES_NONE in bare


@pytest.mark.parametrize("width", [412, 673])
def test_the_picture_size_of_a_custom_card_stays_whole(visit, width: int) -> None:
    page = visit("/lists/custom", width)
    box = _box_of(page, "cc-box")
    assert "500\u00a0×\u00a0700\u00a0PNG" in box.evaluate("(e) => e.textContent")


@pytest.mark.parametrize("text", [1, 2])
def test_the_alert_row_of_the_binder_settings_has_room_around_its_text(visit, text: float) -> None:
    page = visit("/binder/settings", 1280, text, touch=False)
    row = page.locator(".ygrp .yrow", has_text="on your phone").first
    lines, box = row.locator(".lbl").evaluate(INKS), _box(row)
    assert min(i["y"] for i in lines) - box["y"] >= 6 * text
    assert box["y"] + box["h"] - max(i["b"] for i in lines) >= 6 * text


def test_a_tag_keeps_its_dot_on_its_first_line(visit) -> None:
    page = visit("/collection?view=list", 673)
    page.evaluate(
        "() => document.querySelectorAll('.pill.tag:has(.sw) > .t').forEach((t) => {"
        " t.textContent = 'Conventiontrades in the spring'; "
        " t.closest('.pill').parentElement.style.width = '120px'; })"
    )
    pills = [p for p in page.locator(".pill.tag:has(.sw)").all() if p.is_visible()]
    assert pills
    for pill in pills:
        assert abs(_box(pill.locator(".sw"))["mid"] - pill.locator(".t").evaluate(LINE)) <= 5, (
            pill.inner_text()
        )


def test_decks_shows_how_many_decks_it_lists(visit) -> None:
    page = visit("/decks", 1280, touch=False)
    said = page.locator("#fv-decks .ui-sub").inner_text()
    assert int(said) == page.locator("ul.decklist > .deck:visible").count()


def test_the_watch_box_speaks_of_its_price_alert_in_one_sentence(visit) -> None:
    page = visit("/watchlist", 1280, touch=False)
    assert re.search(r"Price alert: [a-z]", page.locator("#w-add").evaluate("(e) => e.textContent"))
    box = _box_of(page, "w-add")
    lefts = {round(_box(f)["x"]) for f in box.locator(".field").all() if f.is_visible()}
    pair = {round(_box(f)["x"]) for f in box.locator(".w-two > .field").all()}
    assert len(pair) == 2 and min(pair) in lefts and len(lefts - pair | {min(pair)}) == 1, (lefts, pair)


def test_the_folder_field_of_many_decks_is_the_shared_field() -> None:
    html = deck_bulk.bulk_html("t", None, "/decks")
    assert "<div class='tree' role='radiogroup' aria-label='Folders'>" in html
    assert "<input type='radio' name='folder_id'" in html


@pytest.mark.parametrize("path", ["/cards", "/search", "/precons"])
@pytest.mark.parametrize(("width", "text", "beside"), [(600, 1, True), (720, 2, False), (1280, 1, True)])
def test_the_way_to_another_search_never_stands_short_on_a_line_of_its_own(
    visit, path: str, width: int, text: float, beside: bool
) -> None:
    page = visit(path, width, text, touch=width < 1280)
    link, field = _box(page.locator("a.xlink:visible")), _box(page.locator(".sp-name .search"))
    row = _box(page.locator(".srow"))
    if beside:
        assert abs(link["mid"] - field["mid"]) <= 2 and link["x"] >= field["x"] + field["w"]
    else:
        assert abs(link["w"] - row["w"]) <= 1 and link["y"] >= field["y"] + field["h"]


@pytest.mark.parametrize("path", ["/cards", "/search", "/precons"])
def test_a_phone_never_shows_the_way_to_another_search_twice(visit, path: str) -> None:
    page = visit(path, 360)
    assert page.locator("a.xlink:visible").count() == 0
    opener = page.locator(".sp-open")
    if opener.is_visible():
        opener.click()
        settled(page)
    shown = page.locator("a.xlink:visible, .sp-xlink-sm a:visible").count()
    assert shown == 1


def test_a_button_that_cannot_add_names_the_reason_that_is_seen() -> None:
    for one in (cardsearch_view.card_row_html, cardsearch_view.card_tile_html):
        off = one({"name": "Island"}, can_add=False, reason="No account is linked.")
        assert " disabled title='No account is linked.' aria-describedby='cs-noadd'" in off
        assert "cs-noadd" not in one({"name": "Island"}, can_add=True, reason="")


@pytest.mark.parametrize(("width", "text"), [(360, 1), (600, 1), (1280, 1), (1280, 2)])
def test_the_sort_of_an_empty_deck_search_never_stands_alone_at_the_side(
    visit, width: int, text: float
) -> None:
    page = visit("/search", width, text, touch=width < 1280)
    sort, bar = _box(page.locator(".rbar .g.sort")), _box(page.locator(".rbar"))
    if width < 940:
        assert abs(sort["w"] - bar["w"]) <= 2, (sort, bar)
    else:
        assert (
            sort["w"] <= max(bar["w"] * 0.32, 180 * text)
            and abs(sort["x"] + sort["w"] - bar["x"] - bar["w"]) <= 2
        )
    button = _box(page.locator(".rbar .g.sort .msel-btn:visible"))
    assert button["x"] + button["w"] >= bar["x"] + bar["w"] - 2 and button["w"] >= sort["w"] * 0.8


@pytest.mark.parametrize("width", [600, 720, 884, 984, 1280])
def test_the_long_word_of_a_folder_name_stays_whole_where_the_row_holds_it(visit, width: int) -> None:
    page = visit("/decks", width, touch=width < 1280)
    for row in page.locator("ul.folderlist .folder").all():
        assert row.locator(".ic").is_visible()
        name = row.locator(".name")
        needs = name.evaluate(
            "(e) => { const c = e.cloneNode(true); c.style.cssText = 'position:absolute;white-space:nowrap';"
            " e.parentElement.append(c); const w = c.getBoundingClientRect().width; c.remove(); return w; }"
        )
        inside = row.locator("a").first.evaluate(
            "(a) => a.clientWidth - parseFloat(getComputedStyle(a).paddingLeft)"
            " - parseFloat(getComputedStyle(a).paddingRight)"
        )
        if " " not in name.inner_text().strip() and needs <= inside - 1:
            assert len({round(i["y"]) for i in name.evaluate(INKS)}) == 1, name.inner_text()


@pytest.mark.parametrize(("width", "text"), [(360, 2), (600, 2), (673, 2)])
def test_the_watchlist_tools_are_equally_wide_where_each_has_its_line(visit, width: int, text: float) -> None:
    page = visit("/watchlist", width, text)
    tools = page.locator(".w-secacts").first.locator("> .btn")
    seen = [_box(t) for t in tools.all() if t.is_visible()]
    assert len(seen) == 2
    if seen[0]["y"] != seen[1]["y"]:
        assert abs(seen[0]["w"] - seen[1]["w"]) <= 1, seen


@pytest.mark.parametrize(("width", "text"), [(360, 1), (360, 2), (1280, 1)])
def test_the_card_viewer_says_why_a_card_can_not_be_added(visit, width: int, text: float) -> None:
    page = visit("/cards?q=s&view=grid", width, text, touch=width < 1280)

    page.add_init_script("""new MutationObserver(() => {
      const r = document.getElementById('cs-results'); if (r) r.dataset.linked = '0'; })
      .observe(document, {childList: true, subtree: true});""")
    reload_page(page)
    assert page.locator("#cs-results").get_attribute("data-linked") == "0"
    page.evaluate(
        sized("(t) => document.documentElement.style.setProperty('font-size', t * 100 + '%', 'important')"),
        text,
    )
    redrawn(page)
    page.locator("#cs-results .pic").first.click()
    add = page.locator(".cardview .acts .btn-primary")
    add.wait_for()
    why = page.locator("#" + add.get_attribute("aria-describedby"))
    assert add.is_disabled() and why.is_visible()
    assert why.inner_text().startswith("Link your Archidekt account")
    settled(page)
    a, b = _box(add), _box(why)
    assert b["y"] >= a["y"] + a["h"] or b["x"] >= a["x"] + a["w"]


@pytest.mark.parametrize(("width", "text"), [(360, 2), (673, 2)])
def test_the_count_of_a_binder_row_reaches_up_to_its_menu(visit, width: int, text: float) -> None:
    page = visit("/collection?view=list", width, text)
    rows = page.locator("ul.colllist > li.row, ul.colllist > .tr.row").all()[:4]
    assert len(rows) == 4
    for row in rows:
        count, dots = _box(row.locator(".qc").first), _box(row.locator(".kebab").last)
        if "roomy" in row.get_attribute("class").split():
            name = _box(row.locator(".cardc .name").first)
            assert name["y"] - 16 * text <= dots["mid"] <= name["y"] + 32 * text, (name, dots)
            assert dots["x"] >= name["x"] + name["w"] - 1, (name, dots)
            continue
        plus = _box(row.locator("form.qty button").last)
        assert abs(plus["mid"] - dots["mid"]) <= 4 * text, (plus, dots)
        assert 0 <= dots["x"] - (count["x"] + count["w"]) <= 32 * text, (count, dots)


def test_every_filter_label_stands_equally_close_to_its_field(visit) -> None:
    page = visit("/cards", 1280, touch=False)
    page.locator(".sp-open").click()
    page.evaluate("() => { document.querySelector('#cs-more-filters').open = true; }")
    redrawn(page)
    gaps = page.locator(".cs-grid > .field").evaluate_all("""(all) => all.flatMap((f) => {
      const l = f.querySelector('label, .l'); if (!f.checkVisibility() || !l) return [];
      const end = l.getBoundingClientRect().bottom;
      const tops = [...f.querySelectorAll('input, select, button, summary')]
        .filter((e) => e.checkVisibility()).map((e) => e.getBoundingClientRect().top - end);
      return tops.length && tops[0] >= 0 ? [[f.innerText.slice(0, 20), tops[0]]] : []; })""")
    assert len(gaps) >= 6
    assert max(g for _, g in gaps) - min(g for _, g in gaps) <= 1, gaps


def test_the_labels_of_the_custom_card_box_stand_equally_close_to_their_fields(visit) -> None:
    box = _box_of(visit("/lists/custom", 1280, touch=False), "cc-box")
    picture = box.locator("#cc-face-f .lp-img p.lbl").evaluate(
        "(l) => l.nextElementSibling.getBoundingClientRect().top - l.getBoundingClientRect().bottom"
    )
    name = box.locator(".field:visible").first.evaluate("""(f) => f.querySelector('input')
      .getBoundingClientRect().top - f.querySelector('label').getBoundingClientRect().bottom""")
    assert abs(picture - name) <= 1, (picture, name)


def test_new_deck_counts_like_every_other_field(visit) -> None:
    page = visit("/decks", 1280, touch=False)
    page.locator("[data-box-open=new-deck], a[href='/decks/new']").first.click()
    settled(page)
    count = page.locator(".mtgbox:visible .nd-cnt")
    assert count.text_content() == ui.counted(0, 120)
    page.locator(".mtgbox:visible input#name").fill("Seven77")
    assert count.text_content() == ui.counted(7, 120)


@pytest.mark.parametrize(
    ("width", "text"), [(360, 1), (360, 2), (600, 1), (600, 2), (884, 2), (1280, 1), (1280, 2)]
)
def test_the_dots_of_a_watchlist_heading_stand_under_the_dots_of_the_rows(
    listed, visit, width: int, text: float
) -> None:
    page = visit("/watchlist", width, text, touch=width < 1280)
    head = page.locator(".w-t .tr.wgrp:has(.kebab)").first
    dots, rows = _box(head.locator(".kebab")), page.locator(".w-t .tr:not(.wgrp) .kebab:visible").all()
    assert rows
    for row in rows:
        other = _box(row)
        assert abs(dots["x"] + dots["w"] - other["x"] - other["w"]) <= 2, (dots, other)
    count = head.locator(".meta").evaluate(INKS)
    assert len({round(i["y"]) for i in count}) == 1, count
    assert all(i["r"] <= dots["x"] + dots["w"] / 4 for i in count), (count, dots)


def test_the_add_button_never_leaves_deck_alone_on_a_line(visit) -> None:
    page = visit("/cards?q=s&view=grid", 1280, 2, touch=False)
    for button in page.locator(".cardgrid .add").all():
        assert button.inner_text().strip().endswith("to\u00a0deck")


@pytest.mark.parametrize("text", [1, 2])
def test_the_fields_of_new_package_start_at_one_edge(visit, text: float) -> None:
    box = _box_of(visit("/decks", 360, text), "newpkg")
    starts = box.locator("input[type=text], .msel-btn, textarea").evaluate_all(
        "(all) => all.filter((e) => e.checkVisibility()).map((e) => getComputedStyle(e).paddingLeft)"
    )
    assert len(starts) >= 2 and len(set(starts)) == 1, starts


@pytest.mark.parametrize(("width", "text"), [(673, 1), (884, 1), (1280, 1), (1280, 2)])
def test_clear_filters_stands_beside_the_sort_of_an_empty_deck_search(visit, width: int, text: float) -> None:
    page = visit("/search?q=alice", width, text, touch=width < 1280)
    sort, clear = _box(page.locator(".rbar .g.sort")), _box(page.locator(".rbar .clr"))
    assert abs(sort["mid"] - clear["mid"]) <= 2 and sort["x"] + sort["w"] <= clear["x"], (sort, clear)
    bar = _box(page.locator(".rbar"))
    assert abs(clear["x"] + clear["w"] - bar["x"] - bar["w"]) <= 2 and sort["w"] >= 160 * text
    assert clear["w"] <= 120 * text and clear["w"] < sort["w"]


@pytest.mark.parametrize(
    ("width", "text"),
    [(600, 1), (640, 1), (720, 1), (900, 1), (1280, 1), (600, 2), (640, 2), (673, 2), (720, 2), (1280, 2)],
)
def test_clear_filters_stands_beside_a_tool_or_fills_a_line_too_narrow_for_two(
    visit, width: int, text: float
) -> None:
    page = visit("/search?q=a", width, text, touch=width < 1280)
    clear = _box(page.locator(".rbar .clr"))
    beside = [
        k
        for k in map(_box, page.locator(".rbar > :is(.g, .segc, .cnt)").all())
        if k and k["w"] and abs(k["mid"] - clear["mid"]) <= 4
    ]
    if not beside:
        bar = _box(page.locator(".rbar"))
        tools = page.locator(".rbar .clr, .rbar .g.sort").evaluate_all(
            """(all) => all.map((e) => { const f = e.style.flex; e.style.flex = 'none';
              e.style.width = 'max-content';
              const w = e.getBoundingClientRect().width; e.style.flex = f; e.style.width = ''; return w; })"""
        )
        assert clear["w"] >= bar["w"] - 2 and sum(tools) + 8 > bar["w"], (clear, bar, tools)


OWNER = """(all, room) => all.flatMap((e) => {
  const name = e.querySelector('.brk, .brk-long');
  const hang = name && name.querySelector('.hang'); if (!hang) return [];
  const tops = (r) => [...new Set([...r.getClientRects()].filter((q) => q.width > 1)
    .map((q) => Math.round(q.top)))];
  const g = document.createRange(); g.setStart(name, 0); g.setEndBefore(hang);
  const own = () => [...g.getClientRects()].reduce((a, q) => a + q.width, 0);
  const whole = own();
  if (room !== null) { e.style.width = (whole + room) + 'px'; e.style.flex = 'none'; }
  const dot = document.createRange(); dot.setStart(hang.firstChild, 1); dot.setEnd(hang.firstChild, 2);
  const d = dot.getBoundingClientRect(), lines = tops(g), q = [...g.getClientRects()].pop();
  const last = document.createRange(); last.selectNodeContents(e.lastChild);
  const w = last.getBoundingClientRect(), info = e.closest('.info').getBoundingClientRect();
  return [{fits: whole <= e.clientWidth, lines: lines.length,
    after: Math.abs(d.top - q.top) <= 3 && d.left >= q.right - 1,
    clear: Math.abs(w.top - d.top) > 3 || w.left >= d.right + 1,
    inside: room !== null || d.right <= info.right}]; })"""


@pytest.mark.parametrize("room", [None, 1, 6, 14, 60, -40])
@pytest.mark.parametrize(("width", "text"), [(320, 1), (360, 1), (900, 1), (1280, 1), (320, 2), (1280, 2)])
def test_a_deck_tiles_long_owner_stays_whole_where_it_fits_and_keeps_its_dot(
    visit, width: int, text: float, room: int | None
) -> None:
    page = visit("/search?owner=Planeswalker_Archivist_of_the_Multiverse", width, text, touch=width < 1280)
    subs = page.locator("ul.decklist .info .sub")
    subs.first.wait_for()
    seen = subs.evaluate_all(OWNER, room)
    assert seen and all(s["after"] and s["clear"] and s["inside"] for s in seen), seen
    assert all((s["lines"] == 1) is s["fits"] for s in seen), seen


BIGGER = sized("(t) => document.documentElement.style.setProperty('font-size', t, 'important')")
EVERY_WORD = sized("""() => { const all = [...document.querySelectorAll('html, body, body *')];
  const was = all.map((e) => parseFloat(getComputedStyle(e).fontSize));
  all.forEach((e, i) => e.style.setProperty('font-size', was[i] * 2 + 'px', 'important')); }""")
FOLDER = "Commander decks in progress for Friday Night Magic"


@pytest.mark.parametrize("size", ["28px", "200%"])
@pytest.mark.parametrize("depth", [1, 2])
def test_a_folder_keeps_its_words_whole_in_the_move_box_of_the_smallest_phone(
    visit, size: str, depth: int
) -> None:
    page = visit("/decks?view=grid", 320)
    page.evaluate(BIGGER, size)
    page.locator("li.deck:not(.pkg) > button.kebab").first.click()
    page.locator(".ctxmenu").get_by_text("Move to folder…").click()
    label = page.locator(".mtgbox .tree label:visible").nth(1)
    label.wait_for()
    label.evaluate(
        """(e, [name, depth]) => { e.querySelector('.nm').textContent = name;
          e.style.paddingLeft = e.style.paddingLeft.replace(/([+] [(]?)0/, '$1' + (depth - 1)); }""",
        [FOLDER, depth],
    )
    settled(page)
    pads = page.locator(".mtgbox .tree label:visible").evaluate_all(
        "(all) => all.slice(0, 2).map((e) => parseFloat(getComputedStyle(e).paddingLeft))"
    )
    assert (pads[1] - pads[0] > 8) is (depth == 2), pads
    broken = label.locator(".nm").evaluate("""(e) => { const t = e.firstChild, out = []; let at = 0;
      for (const w of t.nodeValue.split(' ')) { const g = document.createRange();
        g.setStart(t, at); g.setEnd(t, at + w.length); at += w.length + 1;
        if (new Set([...g.getClientRects()].map((r) => Math.round(r.top))).size > 1) out.push(w); }
      return out; }""")
    icon = _box(label.locator("svg"))
    assert broken == [] and icon["w"] >= 18 and abs(icon["w"] - icon["h"]) <= 1, (broken, icon)


LETTER = """(t) => { const e = t.querySelector('.ini'), g = document.createRange(); g.selectNodeContents(e);
  const T = t.getBoundingClientRect(), r = g.getBoundingClientRect(), n = t.querySelector('.views');
  const V = n && n.checkVisibility() ? n.getBoundingClientRect() : null;
  const half = parseFloat(getComputedStyle(e).fontSize) * .37, mid = r.top + r.height / 2;
  return {inside: r.top >= T.top - 1 && r.bottom <= T.bottom + 1 && r.left >= T.left && r.right <= T.right,
    clear: !V || V.right <= r.left || V.bottom <= mid - half,
    over: V ? V.bottom - r.top : 0, letter: r.height, count: V && V.height}; }"""


@pytest.mark.parametrize("zoom", ["28px", "200%", "", "words"])
@pytest.mark.parametrize(
    ("path", "width", "size"),
    [
        ("/decks?view=grid", 320, "m"),
        ("/decks?view=grid", 1280, "m"),
        ("/decks?view=grid", 360, "s"),
        ("/decks?view=grid", 1280, "s"),
        ("/decks?view=grid", 1280, "l"),
        ("/decks?view=list", 1280, "m"),
        ("/decks/new", 1280, "m"),
    ],
)
def test_the_letter_of_a_deck_without_a_picture_stays_inside_and_off_the_count(
    visit, path: str, width: int, size: str, zoom: str
) -> None:
    page = visit(path, width, touch=width < 1280, size=size)
    if zoom not in ("", "words"):
        page.evaluate(BIGGER, zoom)
    elif zoom:
        page.evaluate(EVERY_WORD)
    settled(page)
    tiles = page.locator(".ndtile .thumb" if path == "/decks/new" else "ul.decklist .thumb.noart")
    tiles.first.wait_for()
    seen = tiles.evaluate_all("(all) => all.map(" + LETTER + ")")
    assert seen and all(t["inside"] and t["clear"] for t in seen), seen
    if zoom == "200%" and "grid" in path:
        assert all(t["over"] <= 1.5 for t in seen), seen


HEBREW, ARABIC = "\u05e9\u05dc\u05d5\u05dd", "\u0633\u0644\u0627\u0645"
PLACES = """(next) => { const e = document.querySelector('ul.decklist .info .sub');
  const w = document.createTreeWalker(e, NodeFilter.SHOW_TEXT), names = [], out = {};
  const box = (n, a, b) => { const g = document.createRange(); g.setStart(n, a); g.setEnd(n, b);
    return [...g.getClientRects()].filter((q) => q.width > 0); };
  for (let n = w.nextNode(); n; n = w.nextNode()) { const v = n.nodeValue;
    if (!out.dot) { const i = v.indexOf('\u00b7');
      names.push(...box(n, 0, i < 0 ? v.length : Math.max(0, i - 1)));
      if (i >= 0) out.dot = box(n, i, i + 1)[0]; }
    if (out.dot && !out.next && v.includes(next)) {
      const i = v.lastIndexOf(next); out.next = box(n, i, i + next.length)[0]; } }
  const top = Math.max(...names.map((q) => q.top));
  out.name = {top, right: Math.max(...names.filter((q) => Math.abs(q.top - top) < 4).map((q) => q.right))};
  return Object.fromEntries(Object.entries(out).map(([k, q]) => [k,
    {top: q.top, left: q.left, right: q.right}])); }"""


def _tile(page: Any, **facts: Any) -> None:
    changed = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 2 * 86400 - 60))
    tile = deckpage.deck_card_html(
        {"id": 7, "name": "Test", "updated_at": changed, **facts},
        cover=None,
        selected=False,
        show_owner="owner" in facts,
    )
    page.evaluate("(h) => { document.querySelector('ul.decklist').innerHTML = h; }", tile)
    redrawn(page)


@pytest.mark.parametrize(
    "name",
    [
        HEBREW,
        ARABIC,
        "alice",
        f"a_b {HEBREW}",
        f"{HEBREW} {ARABIC}",
        "Old decks",
        "x\u202ey alice",
        "alice b\u202eob",
    ],
)
@pytest.mark.parametrize("kind", ["owner", "folder"])
def test_a_name_in_any_script_stays_before_the_fact_that_follows(visit, kind: str, name: str) -> None:
    page = visit("/search?q=a", 1280, touch=False)
    _tile(page, **{kind: name}, views=1234)
    seen = page.evaluate(PLACES, "1,234" if kind == "owner" else "2")
    name_, dot, after = seen["name"], seen["dot"], seen["next"]
    assert name_["right"] <= dot["left"] + 1 and abs(name_["top"] - dot["top"]) <= 4, seen
    assert after["top"] > dot["top"] + 4 or dot["right"] < after["left"], seen


@pytest.mark.parametrize(
    "facts",
    [
        {"owner": "PlaneswalkerArchivistoftheMultiverseandmore"},
        {"owner": "Archivist"},
        {"folder": "Commander decks in progress for Friday"},
        {"folder": HEBREW * 6},
    ],
)
def test_the_dot_behind_a_name_never_starts_a_line(visit, facts: dict[str, str]) -> None:
    page = visit("/search?q=a", 1280, touch=False)
    _tile(page, **facts, views=1234)
    page.evaluate("() => { document.querySelector('ul.decklist .info .sub').style.flex = 'none'; }")
    first = page.evaluate(
        "([next, places]) => { const e = document.querySelector('ul.decklist .info .sub'), out = [];"
        "const at = eval(places); for (let width = 60; width <= 340; width++) {"
        "e.style.width = width + 'px'; const s = at(next);"
        "if (Math.abs(s.dot.top - s.name.top) > 4 || s.name.right > s.dot.left + 1) out.push(width); }"
        "return out; }",
        ["1,234" if "owner" in facts else "2", PLACES],
    )
    assert first == []


WORDS_IN_PIECES = """() =>
  [...document.querySelectorAll('ul.colllist > .tr.row .cardc .name')].flatMap((n) => {
  const t = document.createTreeWalker(n, 4).nextNode(), out = [];
  for (const m of t.data.matchAll(/[^\\s-]+/g)) {
    const r = document.createRange(); r.setStart(t, m.index); r.setEnd(t, m.index + m[0].length);
    if (new Set([...r.getClientRects()].filter((q) => q.width).map((q) => Math.round(q.top))).size > 1)
      out.push(m[0]); }
  return out; })"""


@pytest.mark.parametrize("width", [600, 673, 720, 834])
def test_text_made_larger_on_an_open_binder_list_breaks_no_name_inside_a_word(visit, width: int) -> None:
    page = visit("/collection?view=list", width, 2)
    settled(page)
    assert page.evaluate(WORDS_IN_PIECES) == []
    assert page.evaluate("() => document.documentElement.scrollWidth - innerWidth") <= 0


@pytest.mark.parametrize(("width", "text"), [(320, 1), (340, 1), (360, 1), (320, 2), (360, 2)])
def test_the_button_of_the_dots_lies_over_no_name(visit, width: int, text: float) -> None:
    page = visit("/collection?view=grid", width, text)
    page.evaluate(
        """() => document.querySelectorAll('ul.collgrid .name').forEach(
          (n) => { n.firstChild.data = 'Circle of Protection: Artifacts Circle of'; })"""
    )
    redrawn(page)
    tiles = page.locator("ul.collgrid > li.cc:has(.nm:not(.roomy))").all()
    assert tiles
    for tile in tiles:
        name, dots = _box(tile.locator(".name")), _box(tile.locator(".kebab"))
        beside, below = dots["x"] >= name["x"] + name["w"] - 1, dots["y"] >= name["y"] + name["h"] - 1
        assert dots["h"] >= 44 and (beside or below), (name, dots)


UNDER_THE_DOTS = """() => [...document.querySelectorAll('ul.colllist > .tr.row')].flatMap((row) => {
  const k = row.querySelector('.kebab').getBoundingClientRect();
  return [...row.querySelectorAll('.name, .smline, .tag, .qc *')].filter((e) => {
    const q = e.getBoundingClientRect();
    return q.width && q.right > k.left + 1 && q.left < k.right - 1
      && q.bottom > k.top + 1 && q.top < k.bottom - 1;
  }).map((e) => [row.className, e.className, e.textContent.slice(0, 30), k.height]); })"""


@pytest.mark.parametrize("scripts", [True, False])
@pytest.mark.parametrize("text", [1, 2])
@pytest.mark.parametrize("width", [320, 344, 360, 412])
def test_the_dots_of_a_binder_row_lie_over_no_word(site, width: int, text: int, scripts: bool) -> None:
    server, sid, browser = site
    ctx = browser.new_context(viewport={"width": width, "height": 900}, java_script_enabled=scripts)
    ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
    ctx.route(re.compile(r"https://.*"), lambda route: route.abort())
    large = f"<style>html{{font-size:{14 * text}px!important}}</style></head>"

    def sized_page(route) -> None:
        got = route.fetch()
        route.fulfill(response=got, body=got.text().replace("</head>", large, 1))

    ctx.route(f"{server.base}/collection?*", sized_page)
    page = ctx.new_page()
    try:
        open_page(page, f"{server.base}/collection?view=list")
        if scripts:
            settled(page)
            redrawn(page)
            assert page.locator("ul.colllist > .tr.row.roomy").count()
        assert page.evaluate(UNDER_THE_DOTS) == []
        assert min(_box(k)["h"] for k in page.locator("ul.colllist .kebab").all()) >= 44
    finally:
        ctx.close()


ANYTHING_UNDER_THE_DOTS = """() => {
  const main = document.querySelector('main'), out = [];
  const words = document.createTreeWalker(main, NodeFilter.SHOW_TEXT), texts = [];
  while (words.nextNode()) {
    const n = words.currentNode;
    if (!n.data.trim() || n.parentElement.closest('.sr, script, style, template')) continue;
    const r = document.createRange(); r.selectNodeContents(n);
    for (const q of r.getClientRects()) texts.push([n, q, n.data.trim()]);
  }
  for (const e of main.querySelectorAll('a, button, input, select, summary'))
    if (getComputedStyle(e).visibility !== 'hidden') texts.push([e, e.getBoundingClientRect(), e.outerHTML]);
  for (const dots of main.querySelectorAll('.kebab')) {
    const b = dots.getBoundingClientRect();
    if (b.width < 44 || b.height < 44) out.push(['small', b.width, b.height]);
    for (const [n, q, what] of texts) {
      if (dots.contains(n) || n.contains(dots) || q.width <= 1 || q.height <= 1) continue;
      const wide = Math.min(q.right, b.right) - Math.max(q.left, b.left);
      const high = Math.min(q.bottom, b.bottom) - Math.max(q.top, b.top);
      if (wide > 1 && high > 1) out.push([what.slice(0, 60), Math.round(wide), Math.round(high)]);
    }
  }
  return out; }"""


@pytest.mark.parametrize("scripts", [True, False])
@pytest.mark.parametrize("text", [1, 2])
@pytest.mark.parametrize("width", [320, 340, 360, 390, 412])
@pytest.mark.parametrize("view", ["grid", "list"])
def test_the_press_area_of_the_binder_dots_lies_over_no_text_or_control(
    site, view: str, width: int, text: int, scripts: bool
) -> None:
    server, sid, browser = site
    ctx = browser.new_context(viewport={"width": width, "height": 900}, java_script_enabled=scripts)
    ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
    ctx.route(re.compile(r"https://.*"), lambda route: route.abort())
    large = f"<style>html{{font-size:{14 * text}px!important}}</style></head>"
    turn = iter(range(10_000))

    def longer(name: re.Match[str]) -> str:
        return name[1] + "Circle of Protection: Artifacts Circle of" if next(turn) % 2 else name[0]

    def sized_page(route) -> None:
        got = route.fetch()
        body = re.sub(r"(<span class='name'[^>]*>)[^<]*", longer, got.text())
        route.fulfill(response=got, body=body.replace("</head>", large, 1))

    ctx.route(f"{server.base}/collection?*", sized_page)
    page = ctx.new_page()
    try:
        open_page(page, f"{server.base}/collection?view={view}")
        if scripts:
            settled(page)
            redrawn(page)
        assert page.locator("main .kebab").count() >= 2
        assert page.get_by_text("Circle of Protection: Artifacts Circle of").count()
        assert page.evaluate(ANYTHING_UNDER_THE_DOTS) == []
    finally:
        ctx.close()
