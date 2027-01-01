from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from typing import Any

import pytest

from .test_forum_page import _contest, _reply
from .test_history_page import store_report
from .test_kept_binder_hub_browser import box, boxes, build, chromium, opener, serving, sign_in
from .test_reports_browser import seed_history
from .waits import frame, settled

pytest.importorskip("playwright")

__all__ = ["chromium"]

WIDE_NAME = "Asmoranomardicadaistinaculdacar"
DECK_HELD = "() => document.querySelector('#enter select[name=deck]').disabled"
DECK_READY = "() => !document.querySelector('#enter select[name=deck]').disabled"
IN_DECK = (
    "() => { const s = document.querySelector('#enter select[name=deck]'), a = document.activeElement;"
    " return a === s || a === s.nextElementSibling; }"
)


@pytest.fixture(scope="module")
def site(chromium: Any, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Any]:
    s = build(tmp_path_factory.mktemp("forum_reports"))
    object.__setattr__(s.app.state.gateway.settings, "writes_enabled", True)
    _contest(s.ark)
    _reply(s.ark, 700002, "amy", "Arcane Signet, every time.")
    s.ark.comments.setdefault(s.ark.decks[42].get("comment_root", 300042), [])
    with serving(s):
        sid = sign_in(s)
        now = int(time.time())
        seed_history(s.db, "user-1", now=now)
        store_report(s.db, "user-1", "rep_words", taken_at=now - 200)
        for i, name in enumerate(["Opt", WIDE_NAME, "Sol Ring", "Arcane Signet", "Swamp", "Island"]):
            s.db.put_card_model(name.casefold(), name, "{}", "user-1", now - 60 * i)
        yield s, opener(chromium, s, sid)


@pytest.fixture
def at(site: Any) -> Callable[..., Any]:
    return site[1]


def _empty(page: Any) -> list[str]:
    state = page.locator("#comments .thread .ui-empty")
    state.wait_for(state="visible")
    assert state.locator("p.t").count() == 1 and state.locator("p.d").count() == 1
    return state.locator("p").all_inner_texts()


def test_a_thread_that_takes_no_replies_asks_for_none(at: Callable[..., Any]) -> None:
    with at("/forum/thread/700003", 390) as page:
        assert _empty(page) == [
            "No replies yet",
            "The same thread is on Archidekt; replies there appear here.",
        ]
    with at("/forum/thread/700007", 390) as page:
        assert _empty(page) == [
            "No replies yet",
            "Be the first to write one. The same thread is on Archidekt.",
        ]


def test_a_deck_without_comments_shows_the_standard_empty_state_and_no_zero(at: Callable[..., Any]) -> None:
    with at("/decks/42#comments", 390) as page:
        assert _empty(page) == [
            "No comments yet",
            "Be the first to write one. The same thread is on Archidekt.",
        ]
        assert page.locator("#comments h2").inner_text().strip() == "Comments"


def test_the_preview_and_the_post_read_the_marks_alike(site: Any) -> None:
    s, at = site
    with at("/forum/thread/700002", 1280) as page:
        area = page.locator("#ctext")
        area.fill("bold words")
        area.evaluate("a => a.setSelectionRange(0, a.value.length)")
        page.locator(".rt [data-mark=italic]").click()
        page.locator(".rt [data-mark=bold]").click()
        assert area.input_value() == "_**bold words**_"
        shown = page.evaluate(
            "() => ['_**bold words**_', '**_x_**', '**a _b_ c**', '[**x**](https://example.com/a_b)',"
            " 'my_deck_name', 'https://example.com/a_b_c/_d_/e', '_my_deck_name_', 'élan_vital_deck']"
            ".map(t => [window.MtgComments.preview(t).innerHTML, window.MtgComments.hasMarks(t)])"
        )
        link = 'href="https://example.com/a_b" rel="noopener noreferrer nofollow" target="_blank"'
        assert shown == [
            ["<em><strong>bold words</strong></em>", True],
            ["<strong><em>x</em></strong>", True],
            ["<strong>a <em>b</em> c</strong>", True],
            [f"<a {link}><strong>x</strong></a>", True],
            ["my_deck_name", False],
            ["https://example.com/a_b_c/_d_/e", False],
            ["<em>my_deck_name</em>", True],
            ["élan_vital_deck", False],
        ]
        page.locator(".racts button[type=submit]").click()
        page.locator(".mtgbox .acts button", has_text="Post reply").click()
        page.locator(".comments .cmt", has_text="bold words").wait_for(state="visible")
        stored = str(s.ark.comments[700002][-1])
        assert "**" not in stored and "_bold" not in stored, stored


@pytest.mark.parametrize("width", [390, 1280])
def test_the_box_to_enter_a_deck_starts_in_its_first_field(at: Callable[..., Any], width: int) -> None:
    with at("/forum/thread/700007", width) as page:
        opened = page.locator("#fm-contest .btn", has_text="Enter a deck…")
        page.route("**/api/decks/mine**", lambda route: route.continue_())
        opened.click()
        page.wait_for_function(DECK_READY)
        page.wait_for_function(IN_DECK)
    with at("/forum/thread/700007", width) as page:
        waiting: list[Any] = []
        page.route("**/api/decks/mine**", waiting.append)
        page.locator("#fm-contest .btn", has_text="Enter a deck…").click()
        page.wait_for_function(DECK_HELD)
        page.wait_for_function("() => document.activeElement === document.querySelector('#enter')")
        waiting[0].continue_()
        page.wait_for_function(IN_DECK)
    with at("/forum/thread/700007", width) as page:
        waiting = []
        page.route("**/api/decks/mine**", waiting.append)
        page.locator("#fm-contest .btn", has_text="Enter a deck…").click()
        page.wait_for_function("() => document.activeElement === document.querySelector('#enter')")
        page.locator("#fm-es").focus()
        waiting[0].continue_()
        page.wait_for_function(DECK_READY)
        frame(page)
        assert page.evaluate("() => document.activeElement.id") == "fm-es"


@pytest.mark.parametrize("width", [390, 1280])
def test_the_box_reopened_while_decks_load_starts_in_its_first_field(
    at: Callable[..., Any], width: int
) -> None:
    with at("/forum/thread/700007", width) as page:
        waiting: list[Any] = []
        page.route("**/api/decks/mine**", waiting.append)
        opened = page.locator("#fm-contest .btn", has_text="Enter a deck…")
        opened.click()
        page.wait_for_function(DECK_HELD)
        page.keyboard.press("Escape")
        page.locator("#enter").wait_for(state="hidden")
        opened.click()
        page.wait_for_function("() => document.activeElement === document.querySelector('#enter')")
        waiting[0].continue_()
        page.wait_for_function(IN_DECK)


@pytest.mark.parametrize(
    "text,start,end,kind,want",
    [
        ("say hello there", 4, 10, "italic", "say _hello_ there"),
        ("say hello there", 3, 10, "bold", "say **hello** there"),
        ("say party now", 5, 8, "italic", "say _party_ now"),
        ("one two\nthree", 4, 13, "italic", "one _two_\n_three_"),
        ("say party now", 6, 6, "italic", "say _party_ now"),
        ("say party now", 5, 8, "bold", "say p**art**y now"),
        ("say ", 4, 4, "italic", "say _italic words_"),
    ],
)
def test_the_text_style_buttons_write_marks_that_count(
    at: Callable[..., Any], text: str, start: int, end: int, kind: str, want: str
) -> None:
    with at("/forum/thread/700002", 1280) as page:
        page.wait_for_function("() => document.querySelector('.comments .thread .cmt')")
        box_ = page.locator("form.newcomment textarea")
        box_.fill(text)
        box_.evaluate("(t, r) => { t.focus(); t.setSelectionRange(r[0], r[1]); }", [start, end])
        page.locator(f".rt button[data-mark={kind}]").click()
        assert box_.input_value() == want


def test_both_text_styles_count_on_every_line(at: Callable[..., Any]) -> None:
    with at("/forum/thread/700002", 1280) as page:
        page.wait_for_function("() => document.querySelector('.comments .thread .cmt')")
        words = page.locator("form.newcomment textarea")
        for first, second in (("bold", "italic"), ("italic", "bold")):
            words.fill("one two\nthree")
            words.evaluate("t => { t.focus(); t.setSelectionRange(0, t.value.length); }")
            page.locator(f".rt button[data-mark={first}]").click()
            page.locator(f".rt button[data-mark={second}]").click()
            got = words.input_value().split("\n")
            assert got in (["_**one two**_", "_**three**_"], ["**_one two_**", "**_three_**"]), got


@pytest.mark.parametrize("zoom", [100, 200])
@pytest.mark.parametrize("path,line", [("/forum/Archidekt/General", ".fm-threads"), ("/reports", ".rp-t")])
def test_the_small_line_under_a_title_has_one_text_size(
    at: Callable[..., Any], path: str, line: str, zoom: int
) -> None:
    with at(path, 360, zoom=zoom) as page:
        sizes = page.evaluate(
            "sel => [...document.querySelectorAll(sel + ' .tr .sub')].map(s => {"
            " const w = document.createTreeWalker(s, 4), out = new Set(); let n;"
            " while ((n = w.nextNode())) { const p = n.parentElement;"
            " if (n.data.trim() && p.getClientRects().length && !p.closest('.sr-only, .ui-lbl'))"
            " out.add(getComputedStyle(p).fontSize); } return [...out]; })",
            line,
        )
        assert sizes and all(len(s) == 1 for s in sizes), sizes


def test_a_threads_menu_is_headed_by_its_title_alone(at: Callable[..., Any]) -> None:
    with at("/forum/Archidekt/General", 1280) as page:
        row = page.locator(".fm-threads a.tr", has=page.locator(".t .ui-lbl")).first
        whole = row.locator(".t").inner_text()
        tag = row.locator(".t .ui-lbl").inner_text()
        row.click(button="right")
        head = page.locator(".ctxmenu .head").inner_text()
        assert tag and tag not in head and whole.startswith(head), (whole, head)


@pytest.mark.parametrize("words,said", [("deck", "topics match"), ("snapshots deleted older", "")])
def test_the_live_guide_search_counts_one_topic_as_one(at: Callable[..., Any], words: str, said: str) -> None:
    with at("/guide", 1280) as page:
        hit = {"href": "/guide/x", "title": "T", "part": "P", "snippet": "deck", "word": "deck"}
        n = 2 if said else 1
        page.route("**/guide/search.json**", lambda r: r.fulfill(json={"ok": True, "hits": [hit] * n}))
        page.fill("#guide-q", words)
        page.wait_for_function("() => document.querySelector('#guide-status').textContent")
        want = f"{n} {said}" if said else "1 topic matches"
        assert page.locator("#guide-status").inner_text() == want


def test_a_reports_card_opens_with_the_same_search_from_its_row(at: Callable[..., Any]) -> None:
    with at("/history/reports/rep_words", 1280) as page:
        page.evaluate(
            "() => { const t = document.createElement('div'); t.className = 'rv-cards';"
            " t.innerHTML = \"<div class='tr' data-card='Sol Ring' tabindex='0'><span class='title'>"
            "<span class='t'>Sol Ring</span></span></div><button class='cardlink' data-card='Sol Ring'>"
            "Sol Ring</button>\"; document.querySelector('main').prepend(t); }"
        )
        found = []
        for way in (".rv-cards .tr", ".rv-cards .cardlink"):
            page.locator(way).first.click()
            view = page.locator(".cardview")
            view.wait_for(state="visible")
            found.append(view.locator("a.btn", has_text="Search cards").get_attribute("href"))
            page.keyboard.press("Escape")
            view.wait_for(state="hidden")
        assert found == ["/cards?q=Sol%20Ring"] * 2


@pytest.mark.parametrize("zoom", [100, 200])
def test_every_history_row_has_one_gap_before_its_time(at: Callable[..., Any], zoom: int) -> None:
    with at("/history", 1280, zoom=zoom) as page:
        gaps = page.evaluate(
            "() => [...document.querySelectorAll('.hy-table .sub')].map(s => {"
            " const seen = [...s.children].filter(c => c.getBoundingClientRect().width > 2)"
            "   .map(c => c.getBoundingClientRect());"
            " return seen.slice(1).map((r, i) => Math.round(r.left - seen[i].right)); }).flat()"
        )
        assert len(gaps) >= 3 and max(gaps) - min(gaps) <= 1, gaps


@pytest.mark.parametrize("zoom", [100, 200])
@pytest.mark.parametrize("width", [360, 1280])
def test_the_card_models_page_keeps_one_edge(at: Callable[..., Any], width: int, zoom: int) -> None:
    with at("/history/models", width, zoom=zoom) as page:
        page.evaluate("() => document.querySelectorAll('.mm-page details').forEach(d => { d.open = true; })")
        settled(page)
        frame(page)
        ask = page.evaluate(
            "() => { const q = document.querySelector('.mm-q'), r = document.createRange();"
            " r.selectNodeContents(q.querySelector('summary')); const a = r.getClientRects()[0].left;"
            " r.selectNodeContents(q.querySelector('p')); return [a, r.getClientRects()[0].left]; }"
        )
        assert abs(ask[0] - ask[1]) <= 0.6, ask
        ends = [round(b["r"]) for b in boxes(page, ".mm-item .mm-sum > .chev")]
        assert max(ends) - min(ends) <= 1, ends
        item = box(page, ".mm-item")
        inner = box(page, ".mm-item .mm-body")
        assert abs((item["r"] - 1) - inner["r"]) <= 1.5, (item, inner)


def test_no_card_models_and_no_match_show_the_standard_empty_state(at: Callable[..., Any]) -> None:
    from mtg_gateway import card_models_view

    page_html = card_models_view.page_html([], csrf="x")
    assert "<div class='ui-empty panel'>" in page_html and "No card models yet</p>" in page_html
    with at("/history/models", 390) as page:
        page.fill("#mm-q", "zzz")
        state = page.locator("[data-models-none] .ui-empty")
        state.wait_for(state="visible")
        assert state.locator("p.t").inner_text() == "No card model matches that name"
