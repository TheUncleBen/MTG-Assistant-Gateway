from __future__ import annotations

from typing import Any

import pytest

from .test_kept_searchpanel_select_browser import WIDE, browser, visit  # noqa: F401
from .waits import frame, sized

pytest.importorskip("playwright")

WIDE_WORD = "() => document.querySelector('section.profile').classList.contains('wide-word')"
FRAMES = "async () => { for (let i = 0; i < 40; i++) await new Promise(r => requestAnimationFrame(r)); }"


def profile(row: str, who: str, name: str) -> str:
    return (
        "<div style='width:500px;height:200px'>"
        f"<section class='profile' style='display:block;padding:0;margin:0;border:0;{row}'>"
        f"<div class='who' style='{who}'><div class='uname' style='margin:0;{name}'>Proliferate</div>"
        "</div></section></div>"
    )


def test_a_name_that_did_not_change_is_not_announced_again(visit) -> None:  # noqa: F811
    page = visit(profile("width:400px;height:40px", "width:250px", "width:200px"), how=WIDE)
    page.evaluate(FRAMES)
    page.evaluate(
        "() => { window.__told = 0; document.addEventListener('mtg:wide-word', () => window.__told++); }"
    )
    for _ in range(3):
        page.evaluate("() => window.dispatchEvent(new Event('resize'))")
        frame(page)
    assert page.evaluate("() => window.__told") == 0
    page.evaluate("() => { document.querySelector('section.profile').style.width = '100px'; }")
    page.wait_for_function("() => window.__told === 1", timeout=3000)


def test_a_row_narrowing_at_the_same_height_moves_its_name_down(visit) -> None:  # noqa: F811
    page = visit(profile("width:300px;height:40px", "width:250px", "width:200px"), how=WIDE)
    page.evaluate(FRAMES)
    assert not page.evaluate(WIDE_WORD)
    page.evaluate("() => { document.querySelector('section.profile').style.width = '200px'; }")
    page.wait_for_function(WIDE_WORD, timeout=3000)


def test_a_name_growing_inside_a_row_that_keeps_its_size_is_looked_at_again(visit) -> None:  # noqa: F811
    page = visit(
        profile("width:150px;height:60px", "display:inline-block;white-space:nowrap", "display:inline-block"),
        how=WIDE,
    )
    page.evaluate(FRAMES)
    assert not page.evaluate(WIDE_WORD)
    page.evaluate(sized("() => { document.querySelector('.uname').style.fontSize = '48px'; }"))
    page.wait_for_function(WIDE_WORD, timeout=3000)


def test_bigger_text_is_seen_even_where_no_name_box_changes_size(visit) -> None:  # noqa: F811
    page = visit(
        profile("width:300px;height:60px", "", "width:100px;height:20px;white-space:nowrap;font-size:1rem"),
        how=WIDE,
    )
    page.evaluate(FRAMES)
    assert not page.evaluate(WIDE_WORD)
    page.evaluate(sized("() => { document.documentElement.style.fontSize = '200%'; }"))
    page.wait_for_function(WIDE_WORD, timeout=3000)


LONG = "<br>".join(["one more line"] * 30)


@pytest.mark.parametrize(
    "scroller",
    [
        "<div class='qtyscroll' id='s' style='{box}'>{text}</div>",
        "<div class='spanel'><div class='sp-filters' id='s' style='display:block;{box}'>{text}</div></div>",
        "<nav class='tabbar' id='s' style='display:block;position:static;{box}'>{text}</nav>",
    ],
    ids=["quantity-list", "filter-sheet", "rail-tabs"],
)
def test_every_short_inner_list_fades_where_more_is_below(visit, scroller: str) -> None:  # noqa: F811
    page = visit(scroller.format(box="height:80px;overflow-y:auto", text=LONG), how=WIDE)
    page.wait_for_function("() => document.getElementById('s').classList.contains('more-end')", timeout=3000)


def test_a_card_viewer_drawn_after_the_page_opened_gets_its_fade(visit) -> None:  # noqa: F811
    page = visit("<p>Deck</p>", how=WIDE)
    page.evaluate(FRAMES)
    page.evaluate(
        "text => { const v = document.createElement('div'); v.className = 'cardview';"
        " v.innerHTML = `<div class='info' style='display:block;height:80px;overflow-y:auto'>${text}</div>`;"
        " document.body.appendChild(v); }",
        LONG,
    )
    page.wait_for_function(
        "() => document.querySelector('.cardview .info').classList.contains('more-end')", timeout=3000
    )


def stack(title: str, *names: str) -> str:
    cards = "".join(
        "<div class='c'><span class='ph'><span class='t'>"
        f"<span class='nm'>{n}</span></span><span class='ty'>Artifact</span></span></div>"
        for n in names
    )
    return (
        f"<section class='stack'><div class='stackhead'><h2><span class='title'>{title}</span>"
        "<details class='dd catdd'><summary class='icon-only btn-ghost'>o</summary></details></h2>"
        f"<div class='meta'>cards</div></div><div class='cards'>{cards}</div></section>"
    )


def deck(*stacks: str, width: int = 1100) -> str:
    return (
        "<link rel='stylesheet' href='/static/deck.css'>"
        f"<div style='width:{width}px;container-type:inline-size'>"
        f"<div class='deckview stacks' id='cards'>{''.join(stacks)}</div></div>"
    )


def stacks_of(count: int) -> str:
    return deck(*(stack(f"Kind {i}", "Stone") for i in range(count)))


def opened(go: Any, body: str, *, root: str = "") -> Any:
    page = go(body, how={"viewport": {"width": 1280, "height": 900}})
    if root:
        page.evaluate(sized("size => { document.documentElement.style.fontSize = size; }"), root)
    page.evaluate(FRAMES)
    return page


BOXES = """() => { const d = document.querySelector('.deckview.stacks').getBoundingClientRect();
  return [...document.querySelectorAll('.deckview .stack')].map(s => { const r = s.getBoundingClientRect();
    return {left: r.left - d.left, right: d.right - r.right, width: r.width}; }); }"""


HEADING_LINES = """() => { const t = document.querySelector('.stackhead .title'), r = document.createRange();
  r.selectNodeContents(t); return r.getClientRects().length; }"""

SPILL = (
    "() => { const d = document.querySelector('.deckview.stacks'); return d.scrollWidth - d.clientWidth; }"
)


def test_the_next_card_starts_below_a_pictureless_cards_whole_name(visit) -> None:  # noqa: F811
    long = "Ancestral Keeper of the Seven Silent Lanterns and Every Road Between Them"
    page = opened(visit, deck(stack("Creature", long, "Stone"), stack("Land", "Hill")))
    name, under = page.evaluate(
        "() => { const c = document.querySelectorAll('.deckview .stack:first-of-type .c');"
        " return [c[0].querySelector('.nm').getBoundingClientRect().bottom,"
        " c[1].getBoundingClientRect().top]; }"
    )
    assert under >= name, (name, under)


def test_a_very_long_unbroken_heading_breaks_instead_of_widening_its_stack(visit) -> None:  # noqa: F811
    short = opened(visit, deck(stack("Creature", "Stone"), stack("Land", "Hill")))
    usual = max(b["width"] for b in short.evaluate(BOXES))
    page = opened(visit, deck(stack("Q" * 120, "Stone"), stack("Land", "Hill")))
    assert page.evaluate(HEADING_LINES) > 1
    assert max(b["width"] for b in page.evaluate(BOXES)) <= 1.5 * usual
    assert page.evaluate(SPILL) <= 1


def test_a_stack_is_as_wide_as_its_headings_widest_word_at_large_text(visit) -> None:  # noqa: F811
    short = opened(visit, deck(stack("Creature", "Stone"), stack("Land", "Hill")), root="28px")
    usual = max(b["width"] for b in short.evaluate(BOXES))
    page = opened(visit, deck(stack("Planeswalkersands", "Stone"), stack("Land", "Hill")), root="28px")
    word = page.evaluate(
        "() => { const t = document.querySelector('.stackhead .title'), r = document.createRange();"
        " r.selectNodeContents(t); return {lines: r.getClientRects().length,"
        " stack: t.closest('.stack').getBoundingClientRect().width}; }"
    )
    assert word["lines"] == 1, word
    assert word["stack"] > usual + 2, (word, usual)


def test_stacks_fewer_than_the_columns_stand_close_together_from_the_start(visit) -> None:  # noqa: F811
    boxes = opened(visit, stacks_of(5)).evaluate(BOXES)
    assert abs(min(b["left"] for b in boxes)) <= 1, boxes
    gaps = [b["left"] - a["left"] - a["width"] for a, b in zip(boxes, boxes[1:], strict=False)]
    assert len(gaps) == 4 and all(12 <= g <= 16 for g in gaps), boxes


@pytest.mark.parametrize(("size", "card"), [("s", 140), ("m", 170), ("l", 240)])
def test_two_stacks_keep_to_the_start_in_columns_near_the_card_size(visit, size: str, card: int) -> None:  # noqa: F811
    page = opened(visit, stacks_of(2))
    page.evaluate("s => document.documentElement.setAttribute('data-card-size', s)", size)
    page.evaluate(FRAMES)
    first, second = page.evaluate(BOXES)
    assert second["left"] - first["left"] <= card * 1.35 + 20, (first, second)


def test_a_column_count_that_keeps_undoing_itself_settles_within_three_changes(visit) -> None:  # noqa: F811
    page = opened(visit, stacks_of(4))
    page.evaluate(
        """() => { const d = document.querySelector('.deckview.stacks');
  const last = d.querySelectorAll('.stack')[3];
  let was = d.style.columnCount;
  window.__changes = 0;
  new MutationObserver(() => { const now = d.style.columnCount;
    if (!now || now === was) return;
    was = now; window.__changes++; last.hidden = now === '4';
    document.dispatchEvent(new Event('mtg:wide-word'));
  }).observe(d, {attributes: true, attributeFilter: ['style']});
  last.hidden = true;
  document.dispatchEvent(new Event('mtg:wide-word')); }"""
    )
    page.evaluate(FRAMES)
    assert 1 <= page.evaluate("() => window.__changes") <= 3


def test_a_class_taken_off_and_put_straight_back_lays_no_columns_out_again(visit) -> None:  # noqa: F811
    page = opened(visit, stacks_of(3))
    page.evaluate(
        "() => { window.__laid = 0; new MutationObserver(m => { window.__laid += m.length; })"
        ".observe(document.querySelector('.deckview.stacks'),"
        " {attributes: true, attributeFilter: ['style']}); }"
    )
    page.evaluate(
        "() => { const h = document.querySelector('.stackhead h2');"
        " h.classList.add('seen'); h.classList.remove('seen'); }"
    )
    page.evaluate(FRAMES)
    assert page.evaluate("() => window.__laid") == 0
    page.evaluate("() => document.querySelector('.stackhead h2').classList.add('seen')")
    page.wait_for_function("() => window.__laid > 0", timeout=3000)
