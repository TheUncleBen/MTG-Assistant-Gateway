from __future__ import annotations

from typing import Any

import pytest

from .test_kept_searchpanel_select_browser import WIDE, browser, visit  # noqa: F401
from .test_kept_topbar_6_browser import FRAMES
from .waits import sized

pytest.importorskip("playwright")

MONO = "font:16px/20px monospace;margin:0;padding:0;text-wrap:wrap;letter-spacing:0"
NBSP = "\u00a0"
FIT = "xxxxxx aaaa bbbb"

TOPS = """([sel, words]) => words.map(word => {
  const walk = document.createTreeWalker(document.querySelector(sel), NodeFilter.SHOW_TEXT);
  for (let n = walk.nextNode(); n; n = walk.nextNode()) {
    const at = n.nodeValue.indexOf(word);
    if (at < 0) continue;
    const r = document.createRange();
    r.setStart(n, at); r.setEnd(n, at + word.length);
    const rs = [...r.getClientRects()].filter(q => q.width > 0);
    return {first: Math.round(rs[0].top), last: Math.round(rs[rs.length - 1].top)};
  }
  return null;
})"""


def para(inner: str, width: str, *, ident: str = "p", tag: str = "p", style: str = "") -> str:
    return f"<{tag} id='{ident}' style='{MONO};width:{width};{style}'>{inner}</{tag}>"


def box(inner: str, width: str, style: str = "") -> str:
    return f"<div id='box' style='{MONO};width:{width};{style}'>{inner}</div>"


def opened(go: Any, body: str) -> Any:
    page = go(body, how=WIDE)
    page.evaluate(FRAMES)
    return page


def text(page: Any, sel: str = "#p") -> str:
    return page.evaluate("s => document.querySelector(s).textContent", sel)


def tops(page: Any, *words: str, sel: str = "#p") -> list[dict[str, int]]:
    return page.evaluate(TOPS, [sel, list(words)])


def together(page: Any, first: str = "aaaa", second: str = "bbbb", sel: str = "#p") -> bool:
    a, b = tops(page, first, second, sel=sel)
    return a["last"] == b["first"]


def relaid(page: Any, change: str = "") -> None:
    page.evaluate(
        f"() => {{ {change}; const d = document.createElement('i'); document.body.appendChild(d); }}"
    )
    page.evaluate("() => { document.body.lastElementChild.hidden = true; }")
    page.evaluate(FRAMES)


def test_a_pair_kept_together_stands_on_its_one_line_once_the_line_has_room(visit) -> None:  # noqa: F811
    page = opened(visit, para(FIT, "13ch"))
    assert together(page)
    relaid(page, "document.getElementById('p').style.width = '40ch'")
    assert text(page).replace("\u00a0", " ") == FIT
    box = page.locator("#p").evaluate("e => [e.clientHeight, parseFloat(getComputedStyle(e).lineHeight)]")
    assert box[0] < box[1] * 1.5, box


def test_a_pair_too_wide_for_one_line_is_not_glued_to_stick_out(visit) -> None:  # noqa: F811
    page = opened(visit, box(para("aaaaaaa bbbbbbb", "auto"), "10ch", "display:flex"))
    right = "() => [...['p', 'box']].map(i => document.getElementById(i).getBoundingClientRect().right)"
    p, holder = page.evaluate(right)
    assert p <= holder + 1
    assert not together(page, "aaaaaaa", "bbbbbbb")


HYPHEN = "xxxxxxxxx go Maro-Sorcerer"


def heading(width: str) -> str:
    return para(HYPHEN, width, tag="dt")


def test_a_word_before_a_hyphenated_name_goes_down_with_it(visit) -> None:  # noqa: F811
    page = opened(visit, heading("18ch"))
    go, name = tops(page, "go", "Maro")
    assert go["first"] == name["first"], (go, name)


def test_a_word_moved_beside_a_hyphenated_name_is_put_back_at_the_next_layout(visit) -> None:  # noqa: F811
    page = opened(visit, heading("18ch"))
    relaid(page)
    relaid(page, "document.getElementById('p').style.width = '60ch'")
    assert text(page).replace(NBSP, " ") == HYPHEN


def test_moving_a_word_beside_a_hyphenated_name_does_not_start_another_layout(visit) -> None:  # noqa: F811
    page = opened(visit, heading("18ch"))
    changes = page.evaluate(
        "async () => { let n = 0; new MutationObserver(m => { n += m.length; })"
        ".observe(document.getElementById('p'), {subtree: true, childList: true, characterData: true});"
        " for (let i = 0; i < 20; i++) await new Promise(r => requestAnimationFrame(r)); return n; }"
    )
    assert changes == 0


def test_a_box_already_wider_than_its_text_still_keeps_the_last_two_words_together(visit) -> None:  # noqa: F811
    wide = "<span style='display:inline-block;width:30ch;height:4px'></span>"
    page = opened(visit, para(f"{wide} {FIT}", "13ch"))
    a, b = tops(page, "aaaa", "bbbb")
    assert a["first"] == b["first"], (a, b)


PADDED = "xxxxxx aaaa <b style='padding:0 4ch;font-weight:400'>bbbb</b>"
OVER = "() => { const p = document.getElementById('p'); return p.scrollWidth - p.clientWidth; }"


def test_a_pair_that_would_scroll_its_block_sideways_gets_its_space_back(visit) -> None:  # noqa: F811
    page = opened(visit, para(PADDED, "13ch"))
    assert page.evaluate(OVER) <= 1
    assert not together(page)


def test_a_pair_broken_inside_a_word_beside_a_float_gets_its_space_back(visit) -> None:  # noqa: F811
    float_ = "<span style='float:right;width:8ch;height:20px'></span>"
    page = opened(visit, para(f"{float_}aaaa bbbbbbbb", "16ch", tag="h3", style="overflow-wrap:break-word"))
    for word in tops(page, "aaaa", "bbbbbbbb"):
        assert word["first"] == word["last"], word


def test_a_word_that_would_make_a_greeting_outgrow_its_parent_goes_back(visit) -> None:  # noqa: F811
    page = opened(visit, box(para("Hi Winterbourne-Cast", "auto", tag="dt"), "14ch", "display:flex"))
    p, holder = page.evaluate(
        "() => ['p', 'box'].map(i => document.getElementById(i).getBoundingClientRect().right)"
    )
    assert p <= holder + 1, (p, holder)


SPILL = "() => { const b = document.getElementById('box'); return b.scrollWidth - b.clientWidth; }"


def scroller(*inner: str, width: str) -> str:
    return box("".join(inner), width, "overflow:auto")


def test_the_pair_that_sticks_out_of_a_scroller_is_let_go_before_a_later_one(visit) -> None:  # noqa: F811
    culprit = para(PADDED, "auto", style="display:inline-block")
    fine = para(FIT, "13ch", ident="fine")
    page = opened(visit, scroller(culprit, fine, width="13ch"))
    assert together(page, sel="#fine")
    assert not together(page)
    assert page.evaluate(SPILL) <= 1


def test_a_scroller_made_wider_gives_back_only_as_many_pairs_as_it_takes(visit) -> None:  # noqa: F811
    fine = para(FIT, "13ch", ident="fine")
    row = (
        "<div style='display:flex'>"
        f"{para(PADDED, 'auto', style='flex:1 1 0')}<div style='flex:none;width:18ch'></div></div>"
    )
    page = opened(visit, scroller(fine, row, width="31ch"))
    assert together(page, sel="#fine")
    assert not together(page)


@pytest.mark.parametrize(
    ("panel", "show"),
    [
        pytest.param("<div id='panel' hidden>{}</div>", "#panel", id="a-panel-unhidden"),
        pytest.param(
            "<details id='panel'><summary>More</summary>{}</details>", "#panel summary", id="a-fold-opened"
        ),
    ],
)
def test_text_in_a_panel_is_laid_out_when_the_panel_is_shown(visit, panel: str, show: str) -> None:  # noqa: F811
    page = opened(visit, panel.format(para(FIT, "13ch")))
    assert not page.locator("#p").is_visible()
    if show.endswith("summary"):
        page.locator(show).click()
    else:
        page.evaluate("() => { document.getElementById('panel').hidden = false; }")
    page.evaluate(FRAMES)
    assert together(page), tops(page, "aaaa", "bbbb")


def test_a_changed_text_size_lays_the_lines_out_again(visit) -> None:  # noqa: F811
    page = opened(visit, f"<p id='p' style='margin:0;width:220px;font-family:monospace'>{FIT}</p>")
    page.evaluate(sized("() => { document.body.style.fontSize = '10px'; }"))
    page.evaluate(FRAMES)
    page.evaluate(sized("() => { document.body.style.fontSize = '26px'; }"))
    page.evaluate(FRAMES)
    assert together(page), tops(page, "aaaa", "bbbb")
