from __future__ import annotations

import pytest

from .test_popup_layout_browser import _scale, go, pages  # noqa: F401
from .waits import redrawn, still

SAY = """([kind, text, acts]) => {
  document.querySelectorAll('.toast').forEach((t) => t.remove());
  const make = (tag, cls, words) => { const e = document.createElement(tag); e.className = cls;
    e.textContent = words; return e; };
  const t = make('div', 'toast ' + kind, ''), a = make('span', 'acts', ''), x = make('button',
    'close icon-only', '\\u00d7');
  t.append(make('span', 'msg', text));
  acts.forEach((w) => { const b = make('button', 'btn', w); b.type = 'button'; a.append(b); });
  if (acts.length) t.append(a);
  x.type = 'button';
  t.append(x);
  document.body.append(t);
}"""
SEEN = """() => {
  const t = document.querySelector('.toast'), at = (e) => { const r = e.getBoundingClientRect();
    return {l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width}; };
  const c = getComputedStyle(t), m = t.querySelector('.msg'), a = t.querySelector('.acts'),
    x = t.querySelector('.close');
  return {box: at(t), pad:
    t.getBoundingClientRect().right - parseFloat(c.paddingRight) - parseFloat(c.borderRightWidth),
    msg: at(m), hidden: m.scrollHeight - m.clientHeight, fade: getComputedStyle(m).maskImage !== 'none',
    acts: a ? [...a.children].map(at) : [], line: a ? getComputedStyle(a).boxShadow : 'none', x: at(x),
    edge: parseFloat(c.borderLeftWidth), color: c.borderLeftColor, side: c.borderTopColor,
    ring: parseFloat(getComputedStyle(x).borderTopWidth), rolls: t.scrollHeight - t.clientHeight,
    seen: innerHeight, words: m.textContent};
}"""
LONG = (
    "Sol Ring was added to the deck. Archidekt did not answer in time, so the change waits in the review "
    "page and nothing was lost. "
)


def _say(page, kind: str, text: str, acts: list[str]) -> dict:
    page.evaluate(SAY, [kind, text, acts])
    still(page)
    redrawn(page)
    return page.evaluate(SEEN)


@pytest.mark.parametrize("width,mode", [(360, None), (360, "browser"), (884, None), (1280, "browser")])
@pytest.mark.parametrize("kind", ["deck-toast error", "cards-toast error"])
def test_the_buttons_of_a_message_reach_its_right_edge(go, width: int, mode: str | None, kind: str) -> None:  # noqa: F811
    page = go("/decks/45", width)
    _scale(page, mode)
    got = _say(page, kind, LONG, ["Try again"])
    assert got["acts"][-1]["r"] == pytest.approx(got["pad"], abs=1.5), got
    assert got["acts"][-1]["t"] >= got["x"]["b"] - 1, got
    assert got["line"] == "none", got


def test_a_short_message_has_its_button_and_x_on_one_line(go) -> None:  # noqa: F811
    page = go("/decks/45", 1280)
    got = _say(page, "deck-toast", "Removed Sol Ring.", ["Undo"])
    mid = [(b["t"] + b["b"]) / 2 for b in (got["msg"], got["acts"][0], got["x"])]
    assert max(mid) - min(mid) <= 2 and got["acts"][0]["r"] <= got["x"]["l"] + 1, got


@pytest.mark.parametrize("width", [599, 600, 1280])
def test_every_corner_message_has_one_look(go, width: int) -> None:  # noqa: F811
    page = go("/decks/45", width)
    looks = {}
    for kind in ("deck-toast", "cards-toast", "deck-toast error", "cards-toast error", ""):
        got = _say(page, kind, LONG, ["Undo"])
        looks[kind] = (
            round(got["box"]["w"]),
            got["edge"],
            got["ring"],
            got["side"],
            round(got["box"]["l"]),
        )
    assert len(set(looks.values())) == 1, looks
    assert looks[""][1:3] == (4, 0), looks
    assert (looks[""][0] == 350) == (width >= 600), looks


def test_a_message_longer_than_the_screen_keeps_its_x_and_fades(go) -> None:  # noqa: F811
    page = go("/decks/45", 360, 640)
    _scale(page, "browser")
    got = _say(page, "deck-toast error", LONG * 5, ["Try again"])
    assert got["hidden"] > 50 and got["fade"] and got["rolls"] <= 1, got
    page.evaluate("() => { document.querySelector('.toast > .msg').scrollTop = 90; }")
    redrawn(page)
    now = page.evaluate(SEEN)
    assert now["x"] == got["x"] and now["x"]["t"] >= now["box"]["t"], now
    assert now["acts"][0]["b"] <= now["seen"], now


def test_a_message_never_ends_in_one_word_alone(go) -> None:  # noqa: F811
    page = go("/decks", 360)
    _scale(page, "browser")
    lines = """() => { const m = document.querySelector('.toast > .msg'), r = document.createRange(),
      out = [];
      const w = document.createTreeWalker(m, 4); let t;
      while ((t = w.nextNode())) for (const x of t.data.matchAll(/\\S+/g)) {
        r.setStart(t, x.index); r.setEnd(t, x.index + x[0].length);
        const b = r.getBoundingClientRect(), y = Math.round((b.top + b.bottom) / 2);
        if (out.length && Math.abs(out[out.length - 1][0] - y) < 8) out[out.length - 1][1]++;
          else out.push([y, 1]); }
      return out.map((l) => l[1]); }"""
    alone = []
    for words in ("The copy was made.", "Copied the deck list as Markdown.", "Your picture was saved now."):
        _say(page, "", words, [])
        got = page.evaluate(lines)
        if len(got) > 1 and got[-1] == 1 and got[-2] > 2:
            alone.append((words, got))
    assert alone == []
