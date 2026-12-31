from __future__ import annotations

import pytest

from .test_popup_layout_browser import _scale, go, pages  # noqa: F401
from .waits import open_page, quiet, redrawn, still

LINES = """(e) => {
  const w = document.createTreeWalker(e, 4), r = document.createRange(), out = [];
  let t;
  while ((t = w.nextNode())) for (const m of t.data.matchAll(/[^\\s\\u00a0]+/g)) {
    r.setStart(t, m.index); r.setEnd(t, m.index + m[0].length);
    const b = r.getClientRects()[0];
    if (!b || !b.width) continue;
    const y = (b.top + b.bottom) / 2, l = out[out.length - 1];
    if (l && Math.abs(l[0] - y) < 8) l[1] += ' ' + m[0]; else out.push([y, m[0]]);
  }
  return out.map((l) => l[1]);
}"""


def _lines(page, sel: str) -> list[str]:
    return page.locator(sel).first.evaluate(LINES)


@pytest.mark.parametrize("width", [360, 1280])
@pytest.mark.parametrize(
    "home,tag,cls", [(".row.brew .bd", "span", "tx"), ("main", "p", "cmt-text"), ("main", "p", "aptext")]
)
def test_a_text_keeps_the_line_breaks_a_person_or_a_card_wrote(
    go,  # noqa: F811
    width: int,
    home: str,
    tag: str,
    cls: str,
) -> None:
    page = go("/decks/45?view=brewer", width)
    page.evaluate(
        """([home, tag, cls]) => { const x = document.createElement(tag), h = document.querySelector(home);
          x.textContent = 'When this creature enters, draw 2 cards.\\nFlash\\nEmerge'; x.id = 'rules';
            x.className = cls;
          x.style.display = 'block';
          let at = h;
          if (cls !== 'tx') { at = document.createElement('div'); h.prepend(at);
            at.className = cls === 'aptext' ? 'mtgbox' : 'comments';
            at.style.cssText = 'position:static;display:block';
            const in_ = document.createElement('div'); in_.className = cls === 'aptext' ? 'addpreview' :
              'cmt'; at.append(in_); at = in_; }
          at.prepend(x); }""",
        [home, tag, cls],
    )
    quiet(page)
    still(page)
    redrawn(page)
    assert page.locator("#rules").evaluate("(e) => getComputedStyle(e).whiteSpace").startswith("pre")
    assert _lines(page, "#rules")[-2:] == ["Flash", "Emerge"]


@pytest.mark.parametrize("width,mode", [(412, "browser"), (412, None)])
def test_a_switch_uses_its_tight_step_before_it_stands_in_a_column(go, width: int, mode: str | None) -> None:  # noqa: F811
    page = go("/decks/45", width)
    _scale(page, mode)
    still(page)
    got = page.evaluate(
        """() => [...document.querySelectorAll('.ui-seg')].filter((n) => /Type/.test(n.textContent)
          && /Category/.test(n.textContent)).map((n) => ({col: n.classList.contains('seg-col'),
          tops: new Set([...n.children].map((k) => Math.round(k.getBoundingClientRect().top))).size,
          over: n.scrollWidth - n.clientWidth, cut: [...n.children].some((k) =>
            k.scrollWidth > k.clientWidth + 1)}))"""
    )
    assert got == [{"col": False, "tops": 1, "over": 0, "cut": False}], got


@pytest.mark.parametrize("width", [1024, 1280, 412])
def test_the_chosen_admin_tab_stands_in_the_middle_of_its_row(go, width: int) -> None:  # noqa: F811
    page = go("/admin/settings", width)
    _scale(page, "browser")
    still(page)
    off, start, end = page.evaluate(
        """() => { const n = document.querySelector('.hubseg'),
          c = n.querySelector('[aria-current=page]').getBoundingClientRect();
          const r = n.getBoundingClientRect();
          return [(c.left + c.right - r.left - r.right) / 2, n.scrollLeft,
            n.scrollWidth - n.clientWidth - n.scrollLeft]; }"""
    )
    assert abs(off) <= 2 or (off > 0 and end <= 1) or (off < 0 and start <= 1), (off, start, end)


def test_a_row_of_tabs_the_person_moved_stays_where_it_is(go) -> None:  # noqa: F811
    page = go("/admin/settings", 412)
    page.evaluate("() => { document.querySelector('.hubseg').scrollLeft = 30; }")
    still(page)
    page.evaluate("() => window.dispatchEvent(new Event('resize'))")
    still(page)
    assert page.evaluate("() => document.querySelector('.hubseg').scrollLeft") <= 200


def test_the_full_stop_after_a_link_is_not_underlined(go) -> None:  # noqa: F811
    page = go("/install", 1280)
    got = page.evaluate(
        """() => { const a = document.querySelector('a.mdaddr'), s = a.querySelector('.stop'), out = [];
          for (let e = s; e && e !== a.parentElement;
            e = e.parentElement) out.push(getComputedStyle(e).textDecorationLine);
          const c = getComputedStyle(a.querySelector('code'));
          return {bare: c.backgroundColor === 'rgba(0, 0, 0, 0)' && c.paddingRight === '0px', stop:
            s.textContent, over: out, link: a.querySelector('.under')
            ? getComputedStyle(a.querySelector('.under')).textDecorationLine : '',
            y: Math.abs(s.getBoundingClientRect().bottom - 
              a.querySelector('code').getBoundingClientRect().bottom) < 12}; }"""
    )
    assert got["bare"], got
    assert got["stop"] == "." and set(got["over"]) == {"none"} and got["link"] == "underline" and got["y"], (
        got
    )


def test_words_that_arrive_already_joined_are_still_made_short(go) -> None:  # noqa: F811
    page = go("/decks/45", 412)
    _scale(page, "browser")
    page.evaluate(
        """() => { const p = document.createElement('div'); p.className = 'ui-actions'; p.id = 'late';
          p.innerHTML = '<a class="btn" href="#x">Read the thread on\\u00a0Archidekt</a>';
          document.querySelector('main').prepend(p); }"""
    )
    still(page)
    assert page.locator("#late .sw-s").inner_text() == "Read on Archidekt"


@pytest.mark.parametrize("width,mode", [(360, "browser"), (412, "text")])
def test_no_line_in_the_middle_of_a_text_holds_one_word_because_the_last_two_are_joined(
    go,  # noqa: F811
    width: int,
    mode: str,
) -> None:
    page = go("/decks", width)
    _scale(page, mode)
    alone = []
    for words in (
        "Paper cards only, unless Games says otherwise.",
        "Allow it when the phone asks. This happens once.",
        "Your picture and your name come from your account.",
    ):
        page.evaluate(
            """(w) => { document.getElementById('probe')?.remove(); const p = document.createElement('p');
              p.id = 'probe';
              p.textContent = w; document.querySelector('main').prepend(p); }""",
            words,
        )
        for room in range(180, 330, 6):
            page.evaluate("(w) => { document.getElementById('probe').style.width = w + 'px'; }", room)
            still(page)
            redrawn(page)
            got = _lines(page, "#probe")
            if len(got) > 2 and len(got[-1].split()) == 2 and len(got[-2].split()) == 1:
                wide = page.evaluate("() => document.getElementById('probe').scrollWidth")
                alone.append((room, wide, got))
    assert alone == []


def test_a_chart_fades_where_it_goes_on_after_its_letters_grew(go) -> None:  # noqa: F811
    page = go("/history/reports/r1", 1280)
    page.evaluate(
        """() => { const d = document.createElement('div'); d.className = 'chart-scroll'; d.id = 'probe';
          d.style.width = '300px';
          d.innerHTML = '<svg style="width:280px;height:80px;display:block"></svg>';
            document.querySelector('main').prepend(d); }"""
    )
    still(page)
    state = """() => { const c = document.getElementById('probe').classList;
      return [c.contains('strip-fade'), c.contains('more-end')]; }"""
    assert page.evaluate(state) == [False, False]
    page.evaluate("() => { document.querySelector('#probe svg').style.width = '520px'; }")
    still(page)
    assert page.evaluate(state) == [True, True]


@pytest.mark.parametrize("width", [600, 640, 673])
def test_a_history_row_says_details_from_600_pixels(go, width: int) -> None:  # noqa: F811
    page = go("/history", width)
    got = page.evaluate(
        """() => [...document.querySelectorAll('.ui-table .tr:not(.group):not(.th) .act > .btn')].slice(0, 4)
          .map((b) => [b.innerText.trim(), b.closest('.tr').scrollWidth - b.closest('.tr').clientWidth])"""
    )
    assert got and all(word in ("Details", "Open") and over <= 0 for word, over in got), got


def test_a_long_command_in_a_box_keeps_its_ground_on_each_line_and_inside(go) -> None:  # noqa: F811
    page = go("/install?for=claude-code", 360)
    _scale(page, "browser")
    got = page.evaluate(
        """() => [...document.querySelectorAll('main code')].filter((c) => c.getClientRects().length
          && !c.closest('pre'))
          .map((c) => { const p = c.closest('li, p, div').getBoundingClientRect();
            const s = getComputedStyle(c), b = c.querySelector('.brk');
            return [!b || c.closest('a') || getComputedStyle(b).backgroundColor === s.backgroundColor ?
              s.boxDecorationBreak || s.webkitBoxDecorationBreak : 'the first lines have no ground',
              Math.max(...[...c.getClientRects()].map((q) => q.right)) - p.right]; })"""
    )
    assert got and all(clone == "clone" and over <= 0.6 for clone, over in got), got


def test_the_chosen_row_of_a_pick_list_opens_clear_of_the_fade(go) -> None:  # noqa: F811
    page = go("/search?q=a", 1280, 700)
    _scale(page, "browser")
    page.evaluate(
        """() => { const s = document.createElement('select'); s.id = 'probe'; s.className = 'msel';
          for (let i = 0; i < 40; i++) s.add(new Option('Row ' + i, i, i === 14, i === 14));
          document.querySelector('main').prepend(s); }"""
    )
    still(page)
    page.locator(".msel-btn").first.click()
    still(page)
    got = page.evaluate(
        """() => { const l = document.querySelector('.msel-list'),
          on = l.querySelector('.on').getBoundingClientRect();
          const r = l.getBoundingClientRect(),
            f = 2.5 * parseFloat(getComputedStyle(document.documentElement).fontSize);
          return {end: l.classList.contains('more-end'), start: l.classList.contains('more-start'), low:
            r.bottom - on.bottom,
            high: on.top - r.top, f}; }"""
    )
    assert got["end"] and got["low"] >= got["f"] - 6, got
    assert not got["start"] or got["high"] >= got["f"] - 6, got


def test_the_head_of_a_checklist_looks_like_the_head_of_a_menu(go) -> None:  # noqa: F811
    page = go("/cards", 412)
    got = page.evaluate(
        """() => { const make = (cls) => { const d = document.createElement('div'),
          h = document.createElement('div');
            d.className = cls; h.className = 'head'; h.textContent = 'Rarity'; d.append(h);
            document.querySelector('main').append(d); const c = getComputedStyle(h);
            return [c.fontSize, c.fontWeight, c.textTransform, c.color, c.letterSpacing].join(); };
          return [make('pickm-pop'), make('menu')]; }"""
    )
    assert got[0] == got[1], got


@pytest.mark.parametrize("dark", [False, True])
def test_sign_in_in_the_top_bar_has_an_edge_one_can_see(go, dark: bool) -> None:  # noqa: F811
    page = go("/decks", 1280)
    page.emulate_media(color_scheme="dark" if dark else "light")
    page.context.clear_cookies()
    open_page(page, page.url.split("/decks")[0] + "/guide")
    got = page.evaluate(
        """() => { const a = document.querySelector('.topbar .signin'), bar =
          document.querySelector('.topbar');
          const n = (v) => v.match(/[\\d.]+/g).slice(0, 3).map(Number);
          return [n(getComputedStyle(a).borderTopColor), n(getComputedStyle(bar).backgroundColor),
            parseFloat(getComputedStyle(a).borderTopWidth)]; }"""
    )

    def light(c: list[float]) -> float:
        v = [x / 255 / 12.92 if x / 255 <= 0.03928 else ((x / 255 + 0.055) / 1.055) ** 2.4 for x in c]
        return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]

    a, b = sorted((light(got[0]), light(got[1])))
    assert got[2] == 1 and (b + 0.05) / (a + 0.05) >= 3, (got, (b + 0.05) / (a + 0.05))
