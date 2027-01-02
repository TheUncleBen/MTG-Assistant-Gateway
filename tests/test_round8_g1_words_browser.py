from __future__ import annotations

from typing import Any

import pytest

from .test_look_points_browser import site, visit
from .waits import redrawn, settled, sized

__all__ = ["site", "visit"]

LINES = """(e) => { const out = [], walk = document.createTreeWalker(e, NodeFilter.SHOW_TEXT); let t;
  while ((t = walk.nextNode())) { if (t.parentElement.closest('.sr-only')) continue;
    for (const m of t.data.matchAll(/[^\\s\\u00a0]+/g)) { const g = document.createRange();
      g.setStart(t, m.index); g.setEnd(t, m.index + m[0].length);
      const r = [...g.getClientRects()].pop(); if (!r || r.width < 1) continue;
      const mid = (r.top + r.bottom) / 2, last = out[out.length - 1];
      if (last && Math.abs(last[0] - mid) < r.height * .6) last[1] += ' ' + m[0];
      else out.push([mid, m[0]]); } }
  return out.map(l => l[1]); }"""
FIND = (
    """([sel, words]) => { const e = [...document.querySelectorAll(sel)].find(x =>
      x.getClientRects().length &&
  x.textContent.replace(/\\u00a0/g, ' ').includes(words)); return e ? ("""
    + LINES
    + """)(e) : null; }"""
)
ADD_HTML = """([sel, html]) => { const d = document.createElement('div'); d.innerHTML = html;
  document.querySelector(sel).prepend(...d.childNodes); }"""


def alone(lines: list[str]) -> bool:
    return len(lines) > 1 and any(" " not in x for x in lines)


@pytest.mark.parametrize(
    ("path", "width", "text", "sel", "words", "wanted"),
    [
        ("/", 600, 1, "h1", "Hi ", ["Hi Alexandria", "Winterbourne-Castellanos"]),
        ("/admin/settings", 600, 2, "summary, h2, h3", "Card scanning", ["Card scanning", "(advanced)"]),
        ("/admin/settings", 600, 2, ".mode-pick", "Apply low-risk", ["Apply low-risk", "changes without"]),
        (
            "/account/assistants/default",
            360,
            2,
            ".mode-pick",
            "Apply low-risk",
            ["Apply low-risk", "changes without"],
        ),
        ("/guide/exp-fresh", 720, 2, ".gmain li, .guide li", "90 seconds", None),
    ],
    ids=["home", "a-groups-heading", "a-mode", "a-mode-on-a-phone", "a-number-and-its-unit"],
)
def test_no_word_is_left_alone_by_the_rule_for_last_words(
    visit: Any, path: str, width: int, text: float, sel: str, words: str, wanted: list[str] | None
) -> None:
    lines = visit(path, width, text).evaluate(FIND, [sel, words])
    assert lines
    if wanted:
        assert lines[: len(wanted)] == wanted
    elif words[0].isdigit():
        assert any(words in x for x in lines), lines
    else:
        assert not alone(lines), lines


@pytest.mark.parametrize(
    ("html", "width", "words", "wanted"),
    [
        ("<h2 style='width:7em'>Set the condition</h2>", 412, "Set", "Set the"),
        ("<h3 style='width:10em'>Reality Fracture Commander</h3>", 412, "Reality", "Reality Fracture"),
        ("<h1 style='width:10em'>Email and alerts on Archidekt</h1>", 412, "Email", "Email and alerts"),
        ("<h1 style='width:6em'>Email and alerts on Archidekt</h1>", 412, "Email", "Email and"),
    ],
    ids=["a-box-title", "the-name-of-a-set", "two-lines", "three-lines"],
)
def test_a_title_does_not_leave_its_first_word_alone(
    visit: Any, html: str, width: int, words: str, wanted: str
) -> None:
    page = visit("/decks", width, 1)
    page.evaluate(ADD_HTML, ["main", html])
    redrawn(page)
    settled(page)
    lines = page.evaluate(FIND, ["main h1, main h2, main h3", words])
    assert lines[0] == wanted
    assert not any(" " not in x for x in lines[:-1]), lines


@pytest.mark.parametrize(
    "words",
    [
        "Long categories\u00a0· Commander",
        "Sample Commander Deck\u00a0· Commander",
        "Archidekt sign-ins tied to their owners",
    ],
    ids=["a-short-deck-name", "a-long-deck-name", "an-event"],
)
def test_a_row_of_a_pick_list_leaves_no_word_alone_that_has_room(visit: Any, words: str) -> None:
    page = visit("/decks", 720, 2)
    widths = range(230, 400, 15)
    rows = "".join(
        f"<div class='msel-list' style='position:static;width:{w}px'>"
        f"<button role='option' class='probe' id='p{w}' style='font-size:28px'>{words}</button></div>"
        for w in widths
    )
    page.evaluate(ADD_HTML, ["main", rows])
    redrawn(page)
    settled(page)
    seen = {}
    for w in widths:
        kept = page.evaluate(FIND, [f"#p{w}", words.split()[0]])
        plain = page.evaluate(
            """([id, words]) => { const e = document.getElementById(id).cloneNode(); e.textContent = words;
              e.style.textWrap = 'wrap'; document.getElementById(id).after(e);
              const r = ("""
            + LINES
            + """)(e); e.remove(); return r; }""",
            [f"p{w}", words],
        )
        if " " not in kept[0].replace(" ·", "") and " " in plain[0].replace(" ·", ""):
            seen[w] = [kept, plain]
    assert seen == {}


def test_the_rows_of_the_reports_menu_keep_a_gap(visit: Any) -> None:
    page = visit("/history/reports/r1", 360, 2)
    page.evaluate(
        """() => document.querySelectorAll('main details.dd').forEach(d => {
          if (/Download/.test(d.textContent)) d.open = true; })"""
    )
    redrawn(page)
    settled(page)
    gaps = page.evaluate(
        """() => [...document.querySelectorAll('details[open] .menu :is(a, button)')].filter(e =>
          e.getClientRects().length)
          .map(e => parseFloat(getComputedStyle(e).paddingTop))"""
    )
    assert gaps
    assert min(gaps) > 8


def test_a_date_stays_on_one_line_in_the_deck_results(visit: Any) -> None:
    for width in (360, 800, 834):
        page = visit("/search?q=Thisis", width, 2)
        broken = page.evaluate(
            """() => [...document.querySelectorAll('ul.decklist .ui-when')].filter(e =>
              e.getClientRects().length > 1)
              .map(e => e.textContent)"""
        )
        assert broken == []


def test_a_part_of_a_tiles_line_breaks_at_its_end(visit: Any) -> None:
    lines = visit("/proposals", 884, 2).evaluate(FIND, [".wdg .ui-dots", "from you"])
    assert any(x.startswith("10 from an assistant,") for x in lines), lines
    assert any(x.startswith("5 from you") for x in lines), lines


def test_a_split_tool_name_goes_on_with_the_rest_of_its_line(visit: Any) -> None:
    page = visit("/skill", 360, 2)
    shown = page.evaluate(
        """() => [...document.querySelectorAll('.copytext :is(.brk, .brk-long)')].map(e => {
          const g = document.createRange(); g.selectNodeContents(e);
          const w = [...g.getClientRects()].reduce((s, r) => s + r.width, 0);
          return [w > e.closest('.copytext').clientWidth, getComputedStyle(e).display]; })"""
    )
    assert any(x[0] for x in shown)
    assert {x[1] for x in shown if x[0]} == {"inline"}


def test_the_lock_and_its_sentence_look_alike_in_both_boxes(visit: Any) -> None:
    page = visit("/decks", 720, 2)
    page.evaluate(
        ADD_HTML,
        [
            "main",
            "<div class='mtgbox'><p class='guard-hint'><svg class='i'></svg>"
            "<span class='t'>Locked for a moment: "
            "it opens once you move the mouse or press a key.</span></p></div>",
        ],
    )
    redrawn(page)
    look = page.evaluate(
        """() => { const h = document.querySelector('.mtgbox .guard-hint'), c = getComputedStyle(h);
          return [c.display,
            getComputedStyle(h.querySelector('svg')).color === getComputedStyle(document.body).color,
            getComputedStyle(h.querySelector('.t')).textWrapStyle]; }"""
    )
    assert look == ["flex", False, "pretty"]


def test_the_search_has_one_name(visit: Any) -> None:
    page = visit("/", 360)
    text = page.content()
    assert "Search decks and cards" not in text
    assert "Search cards and decks" in text


def test_a_message_in_the_corner_uses_its_room(visit: Any) -> None:
    said = "The gateway's answer could not be read. Reload the page to see whether the change was made."
    for width, most in ((360, 6), (600, 5), (884, 4)):
        page = visit("/", width, 2)
        page.evaluate("t => MtgCardMenu.toast(t, {error: true})", said)
        page.evaluate(
            sized(
                "() => document.querySelectorAll('.toast, .toast *')"
                ".forEach(e => { e.style.fontSize = '28px'; })"
            )
        )
        redrawn(page)
        settled(page)
        lines = page.evaluate(FIND, [".toast > .msg", "gateway"])
        assert len(lines) <= most, lines


def test_the_x_of_a_message_covers_none_of_its_words(visit: Any) -> None:
    short = "Name copied."
    long = "Removal not saved: the gateway's answer could not be read; nothing else was changed on this page."
    for width in (344, 412, 884):
        page = visit("/", width)
        heights = []
        for said in (short, long):
            page.evaluate("t => MtgCardMenu.toast(t, {error: true})", said)
            redrawn(page)
            settled(page)
            over = page.evaluate(
                """() => { const t = [...document.querySelectorAll('.toast')].pop(),
                  x = t.querySelector('.close').getBoundingClientRect(), g = document.createRange();
                  g.selectNodeContents(t.querySelector('.msg'));
                  return [t.offsetHeight, [...g.getClientRects()].filter(r => r.width > 1 &&
                    r.right > x.left + 1 && r.bottom > x.top + 1 && r.top < x.bottom - 1).length]; }"""
            )
            heights.append(over[0])
            assert over[1] == 0, (width, said)
        assert heights[0] <= 52, (width, heights)


def test_a_message_of_a_success_has_a_green_edge(visit: Any) -> None:
    page = visit("/", 1280, touch=False)
    page.evaluate(ADD_HTML, ["body", "<div class='toast ok'><span class='msg'>Name copied.</span></div>"])
    assert page.evaluate(
        """() => { const p = document.createElement('i'); p.style.color = 'var(--green)';
          document.body.append(p);
          return getComputedStyle(document.querySelector('.toast.ok')).borderLeftColor
            === getComputedStyle(p).color; }"""
    )


@pytest.mark.parametrize("inside", ["<svg class='i' viewBox='0 0 24 24'></svg>Remove pin", "Remove pin"])
def test_a_button_keeps_its_width_while_it_works(visit: Any, inside: str) -> None:
    page = visit("/decks", 600, 2)
    page.evaluate(ADD_HTML, ["main", f"<button id='probe' class='danger'>{inside}</button>"])
    redrawn(page)
    width = "() => document.getElementById('probe').getBoundingClientRect().width"
    before = page.evaluate(width)
    page.evaluate("() => document.getElementById('probe').setAttribute('aria-busy', 'true')")
    redrawn(page)
    assert abs(page.evaluate(width) - before) < 1


def test_an_open_pick_list_is_as_wide_as_its_field(visit: Any) -> None:
    page = visit("/notifications", 1280, touch=False)
    field = page.locator("main .msel-btn").first
    field.click()
    redrawn(page)
    box, listed = field.bounding_box(), page.locator(".msel-list").first.bounding_box()
    assert abs(box["width"] - listed["width"]) < 1


def test_the_ring_on_the_chosen_part_of_a_switch_is_seen_in_the_dark(visit: Any) -> None:
    page = visit("/cards?q=s", 1280, touch=False)
    page.evaluate("() => { document.documentElement.dataset.theme = 'dark'; }")
    redrawn(page)
    page.keyboard.press("Tab")
    page.evaluate(
        """() => [...document.querySelectorAll('.sizeseg [aria-pressed=true]')]
          .find(e => e.getClientRects().length).focus()"""
    )
    redrawn(page)
    seen = page.evaluate(
        """() => { const e = document.activeElement, n = s => s.match(/[\\d.]+/g).slice(0, 3).map(Number);
          const l = c => c.map(x => x / 255).map(x => x <= .03928 ? x / 12.92 : ((x + .055) / 1.055) ** 2.4)
            .reduce((s, x, i) => s + x * [.2126, .7152, .0722][i], 0);
          const a = l(n(getComputedStyle(e).outlineColor)), b = l(n(getComputedStyle(e).backgroundColor));
          return [e.getAttribute('aria-pressed'), (Math.max(a, b) + .05) / (Math.min(a, b) + .05)]; }"""
    )
    assert seen[0] == "true"
    assert seen[1] >= 3, seen


def test_the_ring_of_the_first_row_of_a_group_follows_its_corners(visit: Any) -> None:
    page = visit("/cards?q=s", 1280, touch=False)
    page.evaluate(
        ADD_HTML,
        [
            "main",
            "<div class='cardview'><div class='more' style='border-radius:9px'>"
            "<button>Rulings</button><button>History</button></div></div>",
        ],
    )
    corners = page.evaluate(
        """() => [...document.querySelectorAll('.cardview .more > button')].map(e =>
          { const c = getComputedStyle(e);
          return [c.borderTopLeftRadius, c.borderBottomRightRadius]; })"""
    )
    assert corners[0][0] == "9px"
    assert corners[1][1] == "9px"
