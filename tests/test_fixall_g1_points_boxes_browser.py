from __future__ import annotations

import pytest

from .test_popup_layout_browser import _scale, go, pages  # noqa: F401
from .waits import quiet, redrawn, still

OPEN = """([title, n, acts, tick]) => {
  const d = document.createElement('div'), line = (i) => { const p = document.createElement('p');
    p.textContent = 'Line ' + i + ' of a body text that goes on for some words'; d.append(p); };
  for (let i = 0; i < n; i++) line(i);
  if (tick) { const l = document.createElement('label'); l.className = 'check';
    l.innerHTML = '<input type=checkbox required> <span>Yes, delete my data</span>'; d.append(l);
    for (let i = 0; i < 3; i++) line(i); }
  MtgBox.open({title, body: d, actions: acts.map((a) => MtgBox.button(a[0], a[1]))});
}"""
SEEN = """() => {
  const b = document.querySelector('.mtgbox-scrim .mtgbox'), at = (e) => { const r =
    e.getBoundingClientRect();
    return {l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width}; };
  return {flow: b.classList.contains('flow'), box: at(b), title: at(b.querySelector('h2')), body:
    at(b.querySelector('.body')), hidden: b.querySelector('.body').scrollHeight
    - b.querySelector('.body').clientHeight, acts: [...b.querySelectorAll('.acts > *')].map(at)};
}"""
SAVE = [["Cancel", "btn"], ["Save changes", "primary"]]


def _box(page, title: str, lines: int, acts: list[list[str]], tick: bool = False) -> dict:
    page.evaluate(OPEN, [title, lines, acts, tick])
    quiet(page)
    redrawn(page)
    return page.evaluate(SEEN)


@pytest.mark.parametrize(
    "width,height,mode", [(360, 800, "browser"), (412, 800, "text"), (1280, 640, "text")]
)
def test_a_tall_box_keeps_its_title_and_its_buttons_in_view(go, width: int, height: int, mode: str) -> None:  # noqa: F811
    page = go("/decks", width, height)
    _scale(page, mode)
    got = _box(page, "Export the deck to somewhere else", 30, SAVE)
    assert not got["flow"] and got["hidden"] > 100, got
    page.evaluate("() => { document.querySelector('.mtgbox-scrim .body').scrollTop = 300; }")
    redrawn(page)
    now = page.evaluate(SEEN)
    assert now["title"] == got["title"] and now["acts"] == got["acts"], (got, now)
    assert now["title"]["t"] >= 0 and max(a["b"] for a in now["acts"]) <= height, now


def test_a_box_with_no_room_left_for_its_middle_scrolls_whole(go) -> None:  # noqa: F811
    page = go("/decks", 740, 360)
    _scale(page, "text")
    assert _box(page, "Export the deck to somewhere else", 30, SAVE)["flow"]


PLACE = """(q) => { const box = document.querySelector('.mtgbox-scrim .mtgbox'), at = (e) =>
    e.getBoundingClientRect(), b = at(box.classList.contains('flow') ? box : box.querySelector('.body')),
    l = at(box.querySelector(q));
  return [l.top - b.top, b.bottom - l.bottom, b.bottom - l.top]; }"""


@pytest.mark.parametrize("height,mode", [(480, None), (800, "text"), (640, "browser")])
def test_the_tick_a_box_waits_for_is_never_cut_through_when_it_opens(
    go,  # noqa: F811
    height: int,
    mode: str | None,
) -> None:
    page = go("/decks", 360, height)
    _scale(page, mode)
    cut = {}
    for lines in range(2, 18):
        _box(page, "Delete my data?", lines, [["Cancel", "btn"], ["Delete my data", "danger"]], True)
        top, low, below = page.evaluate(PLACE, "label")
        if top < 0 or (low < 0 and below > 0):
            cut[lines] = (top, low, below)
    assert cut == {}


def test_the_field_in_use_is_in_view_when_a_box_opens(go) -> None:  # noqa: F811
    page = go("/decks", 360, 640)
    _scale(page, "browser")
    cut = {}
    for lines in range(1, 14):
        page.evaluate(
            """(n) => { const d = document.createElement('div');
              for (let i = 0; i < n; i++) { const p = document.createElement('p'); p.textContent = 'Line '
                + i;
                d.append(p); }
              const f = document.createElement('input'); f.type = 'text'; d.append(f);
              MtgBox.open({title: 'Rename', body: d, actions: [MtgBox.button('Save', 'primary')]}); }""",
            lines,
        )
        quiet(page)
        redrawn(page)
        held = page.evaluate("() => document.activeElement.matches('.mtgbox-scrim input')")
        top, low, _below = page.evaluate(PLACE, "input")
        if held and min(top, low) < 0:
            cut[lines] = (top, low)
    assert cut == {}


@pytest.mark.parametrize("width,mode", [(360, None), (360, "browser"), (412, "text")])
def test_two_buttons_of_a_box_on_a_phone_are_equal_and_the_main_one_leads(
    go,  # noqa: F811
    width: int,
    mode: str | None,
) -> None:
    page = go("/decks", width)
    _scale(page, mode)
    _box(page, "Rename this deck", 2, SAVE)
    acts = page.locator(".mtgbox-scrim .acts")
    yes, no = (acts.locator(s).bounding_box() for s in (".primary", "button:not(.primary)"))
    assert no["width"] == pytest.approx(yes["width"], abs=1), (no, yes)
    assert yes["y"] + yes["height"] <= no["y"] or yes["x"] >= no["x"] + no["width"], (no, yes)


@pytest.mark.parametrize(
    "words,like",
    [
        ("Add to deck", "Create"),
        ("Save changes", "Apply"),
        ("Delete everything", "Remove"),
        ("Swap the two", "Replace"),
        ("Withdraw", "Reject"),
    ],
)
def test_the_main_button_of_a_box_has_the_picture_of_its_verb(go, words: str, like: str) -> None:  # noqa: F811
    page = go("/decks", 1280)
    draw = """(words) => { const p = document.createElement('p'); p.textContent = 'x';
      const b = MtgBox.open({title: 'Go on?', body: p, actions: [MtgBox.button('Cancel', 'btn'),
        MtgBox.button(words, 'primary')]});
      return [...document.querySelectorAll('.mtgbox-scrim .acts button')].map((x) =>
        x.querySelector('svg') ? x.querySelector('svg').innerHTML : ''); }"""
    mine, twin, other = (page.evaluate(draw, w) for w in (words, like, "Send"))
    assert mine[0] == "" and mine[1] and mine[1] == twin[1] and mine[1] != other[1], (mine, twin, other)


def test_the_picture_follows_the_words_of_a_button_that_change(go) -> None:  # noqa: F811
    page = go("/decks", 1280)
    got = page.evaluate(
        """() => { const p = document.createElement('p'), y = MtgBox.button('Add', 'primary'),
          pic = () => y.querySelector('svg') && y.querySelector('svg').innerHTML;
          MtgBox.open({title: 'Cards', body: p, actions: [y]}); const was = pic();
          MtgBox.setText(y, 'Delete'); return [was, pic(), y.textContent.trim()]; }"""
    )
    assert got[0] and got[1] and got[0] != got[1] and got[2] == "Delete", got


@pytest.mark.parametrize("mode", [None, "browser"])
def test_a_long_word_of_a_title_does_not_leave_only_its_closing_marks_on_a_line(go, mode: str | None) -> None:  # noqa: F811
    page = go("/decks", 360)
    _scale(page, mode)
    bad = []
    for n in range(34, 62, 3):
        _box(page, "Delete the folder “" + ("Abcdefghij" * 7)[:n] + "”?", 1, SAVE)
        last = page.evaluate(
            """() => { const h = document.querySelector('.mtgbox-scrim h2'),
              w = document.createTreeWalker(h, 4), r = document.createRange(), out = []; let t;
              while ((t = w.nextNode())) for (let i = 0; i < t.length; i++) { r.setStart(t, i);
                r.setEnd(t, i + 1); const q = [...r.getClientRects()].pop(); if (!q || !q.width) continue;
                const y = (q.top + q.bottom) / 2, l = out[out.length - 1];
                if (l && Math.abs(l[0] - y) < 8) l[1] += t.data[i]; else out.push([y, t.data[i]]); }
              return out.pop()[1].trim(); }"""
        )
        if len(last) < 5:
            bad.append((n, last))
    assert bad == []


def test_a_word_with_a_hyphen_does_not_make_a_title_small(go) -> None:  # noqa: F811
    page = go("/decks", 360)
    _scale(page, "browser")
    size = """() => { const h = document.querySelector('.mtgbox-scrim h2');
      return parseFloat(getComputedStyle(h).fontSize) * (parseFloat(h.style.zoom) || 1); }"""
    _box(page, "Edit the tag “Plain words”", 1, SAVE)
    plain = page.evaluate(size)
    _box(page, "Edit the tag “Non-human-creature-tokens-that-fly”", 1, SAVE)
    assert page.evaluate(size) == pytest.approx(plain, abs=0.6)


def test_no_fade_of_a_menu_is_higher_than_24_pixels(go) -> None:  # noqa: F811
    page = go("/decks", 1280)
    _scale(page, "browser")
    got = page.evaluate(
        """() => ['ctxmenu', 'msel-list', 'suggest-list', 'pickm-pop'].map((c) => {
          const d = document.createElement('div'); d.className = c + ' more-end more-start';
          document.querySelector('main').append(d);
          return Math.max(...['::before', '::after'].map((p) => parseFloat(getComputedStyle(d,
            p).height))); })"""
    )
    assert max(got) <= 24.5 and min(got) > 10, got


def test_a_pick_list_is_as_wide_as_its_field_and_its_rows_wrap(go) -> None:  # noqa: F811
    page = go("/decks", 1280)
    page.evaluate(
        """() => { const s = document.createElement('select'); s.className = 'msel'; s.id = 'probe';
          for (const t of ['Any deck', 'Aesi, Tyrant of Gyre Strait: Lands Matter Big Ramp Value Pile (v3)'])
            s.add(new Option(t, t));
          const d = document.createElement('div'); d.style.width = '300px'; d.append(s);
          document.querySelector('main').prepend(d); }"""
    )
    still(page)
    page.locator("#probe + .msel-btn").click()
    redrawn(page)
    got = page.evaluate(
        """() => { const l = document.querySelector('.msel-list').getBoundingClientRect(),
          b = document.querySelector('#probe + .msel-btn').getBoundingClientRect(),
          o = [...document.querySelectorAll('.msel-list [role=option]')].pop();
          return [l.width - b.width, getComputedStyle(o).textWrapStyle || getComputedStyle(o).textWrap,
            o.scrollWidth - o.clientWidth]; }"""
    )
    assert abs(got[0]) <= 2 and got[1] in ("auto", "wrap") and got[2] <= 0, got
