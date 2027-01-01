from __future__ import annotations

from typing import Any

import pytest

from .test_kept_searchpanel_select_browser import browser, visit  # noqa: F401
from .test_kept_topbar_6_browser import FRAMES
from .test_kept_topbar_7_browser import MONO, opened, para, text, tops

pytest.importorskip("playwright")


def fact(kind: str, inner: str, width: str) -> str:
    style = f"{MONO};width:{width};overflow-wrap:break-word"
    return f"<div id='p' class='{kind}' style='{style}'>{inner}</div>"


def glued(page: Any, sel: str = "#p") -> list[str]:
    return page.locator(f"{sel} .glue").all_text_contents()


def same_line(page: Any, a: str, b: str) -> bool:
    first, second = tops(page, a, b)
    return first["last"] == second["first"]


def test_a_tiles_set_and_condition_line_never_starts_a_line_with_its_dot(visit) -> None:  # noqa: F811
    page = opened(visit, fact("ty", "PLST 1 · Near Mint", "6ch"))
    assert same_line(page, "1", "·")


@pytest.mark.parametrize(
    "mark",
    ["class='name'", "class='nm'", "class='title'", "data-name='x'"],
    ids=["name", "nm", "title", "data"],
)
def test_a_cards_name_stays_one_text_node_for_the_scripts_that_read_it(visit, mark: str) -> None:  # noqa: F811
    page = opened(visit, f"<p><span id='n' {mark}>Box of 4 copies (v2)</span></p><p id='p'>4 copies</p>")
    assert page.evaluate("() => document.getElementById('n').firstChild.nodeValue") == "Box of 4 copies (v2)"
    assert glued(page) == ["4 copies"]


def test_a_number_joins_a_unit_word_and_never_the_start_of_a_card_name(visit) -> None:  # noqa: F811
    page = opened(visit, "<p id='p'>Added 1 Arcane Signet and 4 copies of it</p>")
    assert glued(page) == ["4 copies"]


@pytest.mark.parametrize("pair", ["Core (2)", "deck (v3)"])
def test_a_word_stays_on_one_line_with_its_short_bracketed_count(visit, pair: str) -> None:  # noqa: F811
    page = opened(visit, fact("det", f"xxxx {pair}", "10ch"))
    word, count = pair.split()
    assert same_line(page, word, count)


@pytest.mark.parametrize("display", ["flex", "grid"])
def test_a_flex_or_grid_boxs_own_text_is_not_split_into_more_items(visit, display: str) -> None:  # noqa: F811
    body = f"<p id='f' style='display:{display}'>You have 4 copies here</p><p id='p'>4 copies</p>"
    page = opened(visit, body)
    assert page.evaluate("() => document.getElementById('f').children.length") == 0
    assert glued(page) == ["4 copies"]


@pytest.mark.parametrize(
    "after", ["hijk", "<span style='display:inline-block'>hijk</span>"], ids=["words", "a-box-of-its-own"]
)
def test_a_dot_between_facts_ends_a_line_and_never_starts_one(visit, after: str) -> None:  # noqa: F811
    page = opened(visit, fact("det", f"abcdefg · {after}", "11ch"))
    assert same_line(page, "abcdefg", "·")
    assert not same_line(page, "·", "hijk")
    word = tops(page, "hijk")[0]
    assert word["first"] == word["last"], word


def test_a_dot_after_a_word_too_long_for_its_line_still_never_starts_one(visit) -> None:  # noqa: F811
    page = opened(visit, fact("det", "abcdefghijklmnop · z", "8ch"))
    assert same_line(page, "p", "·")


RIGHT = """() => { const p = document.getElementById('p'), r = document.createRange();
  r.selectNodeContents(p);
  return Math.max(...[...r.getClientRects()].map(q => q.right)) - p.getBoundingClientRect().right; }"""


def test_a_dot_held_beside_a_pair_lets_go_when_it_would_stick_out(visit) -> None:  # noqa: F811
    page = opened(visit, para("30 cards abcdefghij · z", "11ch"))
    assert glued(page) == ["30 cards"]
    assert page.evaluate(RIGHT) <= 1


def link(style: str) -> str:
    return f"<a id='a' href='/x' style='{style}'>aaaa bbbb</a>."


def test_a_plain_link_keeps_its_full_stop_outside_and_a_whole_box_takes_it(visit) -> None:  # noqa: F811
    body = f"<p id='p'>See <a id='plain' href='/x'>this</a>.</p><p>{link('display:inline-block')}</p>"
    page = opened(visit, body)
    assert page.locator("#plain").text_content() == "this"
    assert page.locator("#a").text_content() == "aaaa bbbb."


def test_a_full_stop_after_a_box_of_several_lines_stays_after_its_last_word(visit) -> None:  # noqa: F811
    page = opened(visit, para(link("display:inline-block;width:9ch;padding:0;min-height:0"), "9ch"))
    last, stop = tops(page, "bbbb", ".")
    assert last["first"] == stop["first"], (last, stop)


def test_a_pair_let_go_for_want_of_room_is_not_glued_again(visit) -> None:  # noqa: F811
    page = opened(visit, para("4 copies", "5ch"))
    assert glued(page) == []
    changes = page.evaluate(
        "async () => { let n = 0; new MutationObserver(m => { n += m.length; })"
        ".observe(document.getElementById('p'), {subtree: true, childList: true, characterData: true});"
        " for (let i = 0; i < 20; i++) await new Promise(r => requestAnimationFrame(r)); return n; }"
    )
    assert changes == 0


def test_a_pair_wider_than_the_capsule_it_is_in_does_not_stick_out_of_it(visit) -> None:  # noqa: F811
    capsule = f"<span id='c' style='display:inline-block;width:8ch;{MONO}'>save icon (PNG)</span>"
    page = opened(visit, f"<div class='det' style='{MONO};width:40ch'>{capsule}</div>")
    page.evaluate(FRAMES)
    assert glued(page, "#c") == []
    assert text(page, "#c") == "save icon (PNG)"
