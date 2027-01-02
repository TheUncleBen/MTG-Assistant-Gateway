from __future__ import annotations

import copy
from collections.abc import Callable, Iterator
from typing import Any

import pytest

from . import test_kept_binder_hub_browser as hub
from .fake_printings import _card, sol_ring_printings
from .test_cards_browser import png
from .test_deck_extras_browser import _seed as seed_deck
from .test_forum_page import _contest, _reply
from .test_kept_binder_hub_browser import boxes, build, chromium, opener, serving, sign_in
from .test_kept_deckpage_6_browser import WHOLE_WORDS
from .waits import expect, frame, poll, reload_page, settled

__all__ = ["chromium"]

LONG = "Molimo, Maro-Sorcerer"
PICTURED = "dd125949-38c4-470f-9128-b80c4562%04d"
AT_TOP = """(sel) => [...document.querySelectorAll(sel)].map(m => {
  m.scrollIntoView({block: 'center', behavior: 'instant'});
  const r = m.getBoundingClientRect(), c = m.closest('.c');
  const ends = [[.5, .5], [.5, .12], [.5, .88], [.12, .5], [.88, .5]];
  return [c.dataset.card, ends.every(([x, y]) => {
    const e = document.elementFromPoint(r.left + r.width * x, r.top + r.height * y);
    return e && c.contains(e); })];
}).filter(x => !x[1])"""
TITLE = """() => [...document.querySelectorAll('.deckview.stacks .c > .ph')].flatMap(p => {
  const g = document.createRange(); g.selectNodeContents(p.querySelector('.nm'));
  const n = g.getBoundingClientRect(), c = p.parentElement;
  return [...c.querySelectorAll(':scope > .owned, :scope > .finish')].filter(m => {
    const r = m.getBoundingClientRect();
    return r.right > n.left && n.right > r.left && r.bottom > n.top + 1 && n.bottom > r.top + 1;
  }).map(() => c.dataset.card); })"""
KEPT = (
    "() => Object.fromEntries(Object.entries(sessionStorage).filter(([k]) => k.startsWith('mtg-watched'))"
    ".map(([k, v]) => [k, JSON.parse(v).names.join()]))"
)
AFTER = "(e) => getComputedStyle(e, '::after').content"


@pytest.fixture(scope="module")
def site(chromium: Any, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Any]:
    s = build(tmp_path_factory.mktemp("g3"))
    seed_deck(s.ark)
    s.sf.extra_cards = [
        *sol_ring_printings(2),
        _card(9, "plst", "The List", "CMR-365", "2024-02-09", prices={}),
    ]
    rows = s.ark.decks[42]["cards"]
    ring = next(r for r in rows if r["card"]["oracleCard"]["name"] == "Sol Ring")
    mine = s.ark.collections.setdefault("alice", {})
    for i in range(30):
        c = copy.deepcopy(ring["card"])
        c["id"] = 90000 + i
        c["collectorNumber"] = "472" if i in (0, 29) else str(900 + i)
        c["edition"] = {"editioncode": "cmr" if i in (0, 29) else "zz9", "editionname": "x"}
        if i in (0, 29):
            c["edition"]["editioncode"] = "lea" if i else "cmr"
            c["collectorNumber"] = "270" if i else "472"
        mine[90000 + i] = s.ark._collection_row(90000 + i, c, {"quantity": 1})
        mine[90000 + i]["createdAt"] = f"2026-01-{i + 1:02d}T00:00:00Z"
    for i, row in enumerate(rows):
        if i % 3:
            row["card"]["uid"] = PICTURED % i
        if i % 4 == 1:
            row["modifier"] = "Foil"
        if row["card"]["oracleCard"]["name"] == LONG:
            row["card"]["uid"] = ""
            row["card"]["oracleCard"]["manaCost"] = "{4}{G}{G}{G}"
    _contest(s.ark)
    for i in range(3):
        s.ark.forum_threads[710000 + i] = {
            "title": f"Thread {i}",
            "section": "General",
            "type": 0,
            "owner": "amy",
        }
    _reply(s.ark, 700002, "amy", "Arcane Signet, every time.")
    with serving(s), pytest.MonkeyPatch.context() as patch:
        patch.setattr(hub, "PNG", png(50, 70))
        sid = sign_in(s)
        yield s, opener(chromium, s, sid)


@pytest.fixture
def at(site: Any) -> Callable[..., Any]:
    return site[1]


def _printings(page: Any, on_pick: bool = True, on_watch: bool = True, current: str = "null") -> None:
    page.evaluate(
        "([pick, watch, current]) => window.MtgPrintPick.open({name: 'Sol Ring', current: current,"
        " onPick: pick ? () => {} : undefined, onWatch: watch ? () => Promise.resolve() : undefined})",
        [on_pick, on_watch, None if current == "null" else {"set": "cmr", "number": "472"}],
    )
    page.locator(".printpick.open .pptile").first.wait_for()
    settled(page)


@pytest.mark.parametrize(("width", "zoom"), [(390, 100), (884, 100), (1280, 100), (1280, 200), (673, 200)])
def test_every_mark_of_a_stack_is_in_view(at: Callable[..., Any], width: int, zoom: int) -> None:
    with at("/decks/42?view=stacks", width, zoom=zoom) as page:
        marks = ".deckview.stacks .c > .owned, .deckview.stacks .c > .finish"
        assert page.locator(marks).count() > 5
        assert page.evaluate(AT_TOP, marks) == []
        assert page.evaluate(TITLE) == []


def test_a_stack_without_marks_keeps_its_height(at: Callable[..., Any]) -> None:
    with at("/decks/42?view=stacks", 1280) as page:
        steps = page.evaluate(
            """() => [...document.querySelectorAll('.deckview.stacks .c')].filter(c => c.nextElementSibling
              && !c.querySelector(':scope > .ph, :scope > .owned, :scope > .finish')).map(c =>
              (c.nextElementSibling.getBoundingClientRect().top - c.getBoundingClientRect().top)
              / c.getBoundingClientRect().width)"""
        )
        assert steps and all(0.15 < s < 0.19 for s in steps), steps


@pytest.mark.parametrize("width", [673, 884, 1280])
def test_a_long_name_in_a_stack_keeps_the_left_edge(at: Callable[..., Any], width: int) -> None:
    with at("/decks/42?view=stacks", width) as page:
        found = page.evaluate(
            """(long) => { const x = c => { const g = document.createRange();
              g.selectNodeContents(c.querySelector('.ph .nm')); return g.getBoundingClientRect(); };
              const all = [...document.querySelectorAll('.deckview.stacks .c:has(> .ph)')];
              const one = all.find(c => c.dataset.card === long), other = all.find(c => c.dataset.qty === '1'
                && c.parentElement === one.parentElement && !c.querySelector('.wide-word'));
              const m = one.querySelector('.mana');
              return {wide: !!one.querySelector('.wide-word'),
                left: x(one).left - one.getBoundingClientRect().left
                - x(other).left + other.getBoundingClientRect().left,
                top: x(one).top - one.getBoundingClientRect().top - x(other).top
                + other.getBoundingClientRect().top,
                below: m.getBoundingClientRect().top >= x(one).bottom - 2, h: x(one).height}; }""",
            LONG,
        )
        assert abs(found["left"]) <= 1.5 and abs(found["top"]) <= 8, found
        assert page.evaluate(WHOLE_WORDS, ".deckview.stacks .c .ph .nm") == []


@pytest.mark.parametrize("width", [673, 884])
def test_the_wide_add_category_button_stands_clear_of_the_stacks(at: Callable[..., Any], width: int) -> None:
    with at("/decks/42?view=stacks", width, zoom=200) as page:
        page.locator(".deckview .addcat").wait_for()
        low = max(b["b"] for b in boxes(page, ".deckview .stack"))
        assert boxes(page, ".deckview .addcat")[0]["y"] - low >= 12


def test_the_ring_of_a_text_row_clears_its_price(at: Callable[..., Any]) -> None:
    with at("/decks/42?view=text", 360) as page:
        gaps = page.evaluate(
            """() => [...document.querySelectorAll('.deckview .row')].map(r => {
              const p = r.querySelector(':scope > .price'), g = document.createRange();
              g.selectNodeContents(p);
              return r.getBoundingClientRect().right - g.getBoundingClientRect().right; })"""
        )
        assert gaps and min(gaps) >= 2, min(gaps)


@pytest.mark.parametrize("view", ["grid", "table"])
def test_the_foil_mark_is_square_at_double_text(at: Callable[..., Any], view: str) -> None:
    with at(f"/decks/42?view={view}", 884, zoom=200) as page:
        mark = boxes(page, ".deckview .finish")[0]
        assert mark["w"] >= 0.95 * mark["h"], mark


@pytest.mark.parametrize("zoom", [100, 200])
def test_the_plus_of_add_a_card_grows_with_the_text(at: Callable[..., Any], zoom: int) -> None:
    with at("/decks/42", 390, zoom=zoom) as page:
        size, room = page.locator("#quick").evaluate(
            "e => ['backgroundSize', 'paddingLeft'].map(k => parseFloat(getComputedStyle(e)[k]))"
        )
        assert size == pytest.approx(16 * zoom / 100, abs=0.5) and room >= size + 14


def test_a_two_line_owner_name_stands_in_the_middle(at: Callable[..., Any]) -> None:
    with at("/decks/42", 1280) as page:
        assert page.locator(".banner .owner").evaluate("e => getComputedStyle(e).textAlign") == "center"
        page.locator(".banner h1").evaluate("e => { e.textContent = 'Planeswalker'.repeat(9); }")
        page.evaluate("() => window.dispatchEvent(new Event('resize'))")
        page.locator(".banner h1.long-word").wait_for()
        assert page.locator(".banner .owner").evaluate("e => getComputedStyle(e).textAlign") == "start"


@pytest.mark.parametrize(("width", "edge"), [(440, "right"), (230, "left")])
def test_the_notes_of_a_share_list_end_on_one_edge(at: Callable[..., Any], width: int, edge: str) -> None:
    with at("/decks/42", 1280) as page:
        got = page.evaluate(
            """(width) => { const b = document.createElement('div');
              b.style.cssText = 'container-type:inline-size;width:' + width + 'px';
              b.innerHTML = '<div class="sharebox"><a class="sharerow"><svg></svg><span class="t">A</span>'
                + '<small>words</small></a></div>'; document.querySelector('main').append(b);
              return getComputedStyle(b.querySelector('small')).textAlign; }""",
            width,
        )
        assert got == edge


@pytest.mark.parametrize(("width", "wide"), [(599, True), (600, False)])
def test_a_deck_message_has_the_limit_of_every_message(
    at: Callable[..., Any], width: int, wide: bool
) -> None:
    with at("/decks/42", width) as page:
        page.evaluate(
            "() => { const t = document.createElement('div'); t.className = 'toast deck-toast';"
            " t.innerHTML = '<span class=\"msg\">Saved.</span>'; document.body.append(t); }"
        )
        assert (boxes(page, ".deck-toast")[0]["w"] > 500) is wide


@pytest.mark.parametrize("width", [390, 1280])
def test_the_formats_of_the_viewer_are_tags(at: Callable[..., Any], width: int) -> None:
    with at("/decks/42", width) as page:
        page.evaluate(
            "() => window.MtgCardView.open({name: 'Sol Ring', links: [], text: 'x',"
            " legal: 'commander,duel,legacy,historic,historicbrawl'})"
        )
        page.locator(".cardview.open .legal .chips > *").first.wait_for()
        looks = page.evaluate(
            "() => [...document.querySelectorAll('.cardview .legal .chips > *')].map(e => {"
            " const s = getComputedStyle(e); return [parseFloat(s.paddingLeft), parseFloat(s.borderTopWidth),"
            " s.backgroundColor, s.borderTopColor]; })"
        )
        assert len(looks) == 5
        assert all(pad >= 4 and (edge > 0 or fill != "rgba(0, 0, 0, 0)") for pad, edge, fill, _ in looks), (
            looks
        )


@pytest.mark.parametrize(("width", "height"), [(1000, 900), (1280, 800)])
def test_no_picture_shows_under_the_buttons_of_the_printing(
    at: Callable[..., Any], width: int, height: int
) -> None:
    with at("/decks/42", width, zoom=200, height=height) as page:
        _printings(page)
        seen = page.evaluate(
            """() => { const a = document.querySelector('.ppacts').getBoundingClientRect(),
              b = document.querySelector('.ppbox'), r = b.getBoundingClientRect();
              const hits = [];
              for (let y = a.bottom - 3; y < r.bottom - b.clientTop - 1; y += 2) {
                const e = document.elementFromPoint(a.left + a.width / 2, y);
                if (e && e.closest('.ppbig, .ppinfo')) hits.push(Math.round(y)); }
              return hits; }"""
        )
        assert seen == []
        use = boxes(page, ".ppuse")[0]
        assert use["b"] <= height
        page.locator(".printpick .ppbox").evaluate("e => e.scrollTo(0, e.scrollHeight)")
        frame(page)
        assert boxes(page, ".ppuse")[0]["b"] <= boxes(page, ".printpick .ppbox")[0]["b"] - 4


def test_in_my_binder_reads_every_row_of_the_name(at: Callable[..., Any]) -> None:
    with at("/decks/42", 1280) as page:
        asked: list[str] = []
        page.on("request", lambda r: asked.append(r.url) if "/collection/api/rows" in r.url else None)
        _printings(page)
        page.locator(".ppscope [data-scope=mine]").click()
        expect(page.locator(".pptile", has_text="CMR #472")).to_be_visible()
        expect(page.locator(".pptile", has_text="LEA #270")).to_be_visible()
        assert page.locator(".pptile").count() == 2
        assert len(asked) == 2, asked


def test_a_binder_page_that_fails_midway_says_so(at: Callable[..., Any]) -> None:
    with at("/decks/42", 1280) as page:
        page.route("**/collection/api/rows?*offset*", lambda r: r.abort())
        _printings(page)
        page.locator(".ppscope [data-scope=mine]").click()
        expect(page.locator(".ppstatus.error")).to_contain_text("Your binder could not be read.")
        assert page.locator(".ppscope [data-scope=all]").get_attribute("aria-pressed") == "true"


def test_the_shown_printing_is_framed(at: Callable[..., Any]) -> None:
    framed = "() => [...document.querySelectorAll('.pptile.on .ppsetname')].map(e => e.textContent)"
    with at("/decks/42", 1280) as page:
        _printings(page)
        shown = page.locator(".pppreview h3").inner_text().replace("\u00a0", " ")
        assert page.evaluate(framed) == [shown]
        other = page.locator(".pptile").nth(2)
        other.hover()
        name = other.locator(".ppsetname").inner_text()
        expect(page.locator(".pppreview h3")).to_have_text(name)
        assert page.evaluate(framed) == [name]
        page.locator(".pptile").nth(1).click()
        assert page.evaluate(framed) == [page.locator(".pptile").nth(1).locator(".ppsetname").inner_text()]


def test_the_order_of_the_printings_has_the_sort_picture(at: Callable[..., Any]) -> None:
    with at("/decks/42", 1280) as page:
        _printings(page)
        sort = page.locator(".ppfilters .ui-sort .msel-btn")
        assert sort.count() == 1 and sort.inner_text() == "Newest first"
        page.locator(".ppfilters select").nth(3).select_option("cheapest")
        prices = [t for t in page.locator(".pptile .ppprice").all_inner_texts() if t.startswith("$")]
        assert prices[0] == "$0.95"


def test_the_main_button_of_a_printing_leads_where_they_stack(at: Callable[..., Any]) -> None:
    order = (
        "() => [...document.querySelectorAll('.ppacts > *')].filter(e => e.offsetWidth)"
        ".map(e => e.textContent)"
    )
    with at("/decks/42", 1280) as page:
        _printings(page)
        assert page.evaluate(order) == ["Use this printing", "Watch this printing"]
        page.locator(".ppwatch").click()
        expect(page.locator(".ppwatched")).to_be_visible()
        assert page.evaluate(order) == ["Use this printing", "On your watchlist", "Open the watchlist"]


def test_the_tags_of_a_printing_differ_from_their_tile(at: Callable[..., Any]) -> None:
    with at("/decks/42", 1280) as page:
        _printings(page)
        fills = page.evaluate(
            "() => ['.pptile .ppchip', '.pptile'].map(s =>"
            " getComputedStyle(document.querySelector(s)).backgroundColor)"
        )
        assert fills[0] != fills[1]


def test_a_printing_without_a_price_shows_the_dash_of_every_price_tile(at: Callable[..., Any]) -> None:
    with at("/decks/42", 1280) as page:
        _printings(page)
        none = page.locator(".pptile", has_text="PLST").locator(".ppprice")
        assert none.locator(".unpriced-big").inner_text() == "—"
        assert none.locator(".unpriced-big").get_attribute("aria-hidden") == "true"
        assert none.locator(".unpriced-cap").inner_text() == "Not priced yet"


@pytest.mark.parametrize(("width", "zoom"), [(884, 200), (1280, 100), (390, 200)])
def test_the_year_of_a_printing_never_stands_alone(at: Callable[..., Any], width: int, zoom: int) -> None:
    with at("/decks/42", width, zoom=zoom) as page:
        _printings(page)
        alone = page.evaluate(
            """() => [...document.querySelectorAll('.pptile .ppcode')].filter(c => {
              const w = document.createTreeWalker(c, NodeFilter.SHOW_TEXT); let last, n;
              while ((n = w.nextNode())) last = n;
              const g = document.createRange(), at = i => { g.setStart(last, i); g.setEnd(last, i + 1);
                return Math.round(g.getBoundingClientRect().top); };
              const len = last.length, y = at(len - 1);
              return Math.abs(at(Math.max(0, len - 8)) - y) > 3; }).map(c => c.textContent)"""
        )
        assert alone == []


def test_the_filters_of_the_printings_stand_in_full_rows(at: Callable[..., Any]) -> None:
    with at("/decks/42", 600) as page:
        _printings(page)
        rows: dict[int, int] = {}
        for b in boxes(page, ".ppfilters .msel-btn"):
            rows[round(b["y"])] = rows.get(round(b["y"]), 0) + 1
        assert list(rows.values()) == [2, 2]


@pytest.mark.parametrize("width", [390, 1280])
def test_printings_that_fail_offer_try_again_on_their_own_row(at: Callable[..., Any], width: int) -> None:
    with at("/decks/42", width) as page:
        page.route("**/scan/api/**", lambda r: r.abort())
        page.evaluate("() => window.MtgPrintPick.open({name: 'Sol Ring', onPick: () => {}})")
        note = page.locator(".ppstatus.error")
        note.wait_for()
        settled(page)
        again = note.locator("button")
        assert again.inner_text() == "Try again" and "etry" not in note.inner_text().replace("Try", "")
        words = note.locator(".pperr").bounding_box()
        box, all_ = again.bounding_box(), note.bounding_box()
        assert words and box and all_
        assert box["y"] >= words["y"] + words["height"]
        assert all_["x"] + all_["width"] - box["x"] - box["width"] <= 20


def test_the_viewer_also_says_try_again(at: Callable[..., Any]) -> None:
    with at("/decks/42", 1280) as page:
        page.route("**/rulings*", lambda r: r.abort())
        page.route("**/rulings/**", lambda r: r.abort())
        page.evaluate("() => window.MtgCardView.open({name: 'Sol Ring', links: [], text: 'x'})")
        page.locator(".cardview .cv-disc", has_text="Rulings").click()
        expect(page.locator("#cardview-rulings button")).to_have_text("Try again")


@pytest.mark.parametrize(
    ("width", "timed"), [(1280, False), (884, False), (720, False), (673, False), (600, True), (390, True)]
)
def test_a_thread_line_has_a_dot_only_before_words(at: Callable[..., Any], width: int, timed: bool) -> None:
    with at("/forum/Archidekt/General", width) as page:
        line = page.locator("a.tr .sub .ui-dots").first
        when = line.locator(".fm-when")
        shown = when.is_visible()
        last = line.locator("> span").nth(1).evaluate(AFTER)
        assert (last == '"·"') is shown, (shown, last)
        if width in (390, 1280):
            assert shown is timed


def test_the_first_post_has_the_room_of_every_box(at: Callable[..., Any]) -> None:
    for zoom in (100, 200):
        with at("/forum/thread/700002", 1280, zoom=zoom) as page:
            pads = page.evaluate(
                "() => ['.fm-post', '#comments'].map(s =>"
                " getComputedStyle(document.querySelector(s)).padding)"
            )
            assert pads[0] == pads[1]


def test_a_forum_count_stands_apart_from_its_label(at: Callable[..., Any]) -> None:
    for width, zoom in ((390, 100), (600, 115)):
        with at("/forum", width, zoom=zoom) as page:
            gaps = page.evaluate(
                """() => [...document.querySelectorAll('.fm-n > .cl')].filter((e) => e.offsetWidth)
                  .map((e) => {
                  const a = document.createRange(), b = document.createRange();
                  a.selectNodeContents(e); b.selectNodeContents(e.parentElement.querySelector('.cv'));
                  return b.getBoundingClientRect().left - a.getBoundingClientRect().right; })"""
            )
            assert gaps and min(gaps) >= 4, (width, gaps)


@pytest.mark.parametrize("width", [390, 1280])
def test_an_empty_contest_entry_shows_its_faults_at_the_fields(at: Callable[..., Any], width: int) -> None:
    with at("/forum/thread/700007", width) as page:
        page.locator("#fm-contest .btn", has_text="Enter a deck…").click()
        page.wait_for_function("() => !document.querySelector('#enter select[name=deck]').disabled")
        press = page.locator("button[form=fm-enter-f]")
        press.click()
        pick = page.locator("#enter .field", has=page.locator("select[name=deck]"))
        expect(pick.locator(".field-err")).to_have_text("Pick a deck first.")
        button = pick.locator(".msel-btn")
        assert button.get_attribute("aria-invalid") == "true" and button.evaluate(
            "e => e === document.activeElement"
        )
        assert button.get_attribute("aria-describedby") == pick.locator(".field-err").get_attribute("id")
        red = "e => getComputedStyle(e).borderTopColor"
        edge = button.evaluate(red)
        under = pick.locator(".field-err").bounding_box()["y"] - button.bounding_box()["y"]
        assert 0 < under <= button.bounding_box()["height"] + 12
        page.locator("#enter select[name=deck]").evaluate(
            "s => { s.selectedIndex = s.options.length - 1;"
            " s.dispatchEvent(new Event('change', {bubbles: true})); }"
        )
        expect(pick.locator(".field-err")).to_be_hidden()
        assert button.get_attribute("aria-invalid") is None and button.evaluate(red) != edge
        press.click()
        text = page.locator("#enter .field", has=page.locator("textarea"))
        expect(text.locator(".field-err")).to_have_text("A summary is required.")
        assert page.locator("#fm-es").get_attribute("aria-invalid") == "true"
        assert page.locator("#enter .boxnote:visible").count() == 0
        page.locator("#fm-es").fill("x")
        expect(text.locator(".field-err")).to_be_hidden()


def test_a_wrong_link_address_shows_its_fault_at_the_field(at: Callable[..., Any]) -> None:
    with at("/forum/thread/700002", 1280) as page:
        page.locator(".rt [data-mark=link]").click()
        page.locator(".mtgbox .acts button", has_text="Add link").click()
        expect(page.locator(".mtgbox .field .field-err")).to_contain_text("starts with http")
        assert page.locator("#rt-url").get_attribute("aria-invalid") == "true"
        assert page.locator(".mtgbox .boxnote:visible").count() == 0


def test_a_deck_comment_is_asked_for_above_its_button(at: Callable[..., Any], site: Any) -> None:
    s, _ = site
    with at("/decks/42", 1280) as page:
        assert "“alice”" in page.locator(".newcomment .pub").inner_text()
        page.locator("#ctext").fill("Nice deck")
        page.locator(".newcomment button[type=submit]").click()
        bar = page.locator(".newcomment > .confirmbar")
        bar.wait_for()
        assert bar.bounding_box()["y"] < page.locator(".newcomment .racts").bounding_box()["y"]
        bar.locator("button", has_text="Post").click()
        page.locator(".comments .cmt", has_text="Nice deck").wait_for()


def test_an_unknown_end_of_a_social_change_is_not_called_unchanged(at: Callable[..., Any]) -> None:
    with at("/decks/42", 1280) as page:
        page.evaluate("() => { window.MtgFetch.answer = () => Promise.reject(new Error('x')); }")
        page.locator("[data-social=vote]").click()
        page.locator(".social .confirm button").first.click()
        note = page.locator(".banner .social .note")
        expect(note).to_contain_text("it is not known whether the like was changed")
        page.locator("#ctext").fill("Nice deck")
        page.locator(".newcomment button[type=submit]").click()
        page.locator(".newcomment .confirmbar button", has_text="Post").click()
        lost = page.locator(".newcomment .notice.error")
        expect(lost).to_contain_text("it is not known whether the comment was posted")
        expect(lost).to_contain_text("Your text is still in the box.")
        assert page.locator("#ctext").input_value() == "Nice deck"


def test_the_kept_watched_names_belong_to_one_member(at: Callable[..., Any]) -> None:
    with at("/cards?q=sol", 1280) as page:
        poll(
            page, lambda: page.evaluate("() => Object.keys(sessionStorage).some(k => /^mtg-watched/.test(k))")
        )
        asked: list[str] = []
        page.on("request", lambda r: asked.append(r.url) if "/watchlist/api/names" in r.url else None)
        reload_page(page)
        settled(page)
        assert asked == []
        first = page.evaluate(KEPT)
        page.locator("header.topbar [data-who]").evaluate("e => e.setAttribute('data-who', 'another')")
        page.evaluate("() => MtgCardMenu.watch({name: 'Sol Ring'})")
        assert page.evaluate(KEPT) == first and "sol ring" not in str(first)


def test_the_binder_link_of_the_card_menu_has_one_name(at: Callable[..., Any]) -> None:
    with at("/decks/42", 1280) as page:
        page.route(
            "**/collection/api/add", lambda r: r.fulfill(json={"ok": True, "added": [{"name": "Sol Ring"}]})
        )
        page.evaluate("() => window.MtgCardMenu.collect('Sol Ring')")
        expect(page.locator(".toast .btn")).to_have_text("Open binder")
