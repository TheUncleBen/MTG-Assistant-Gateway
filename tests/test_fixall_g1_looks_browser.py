from __future__ import annotations

import pytest

from .test_popup_layout_browser import _scale, go, pages  # noqa: F401
from .waits import open_page, quiet, redrawn

PUT = """([html, id]) => { const d = document.createElement('div'); d.id = id; d.innerHTML = html;
  document.querySelector('main').prepend(d); }"""


def _put(page, html: str) -> None:
    page.evaluate(PUT, [html, "probe"])
    quiet(page)
    redrawn(page)
    page.wait_for_timeout(150)


def _style(page, sel: str, prop: str) -> str:
    return page.locator(sel).first.evaluate("(e, p) => getComputedStyle(e).getPropertyValue(p)", prop)


@pytest.mark.parametrize("size", [".85rem", "1rem"])
def test_the_gap_after_a_dot_grows_with_the_line_it_stands_in(go, size: str) -> None:  # noqa: F811
    page = go("/decks", 1280)
    _put(page, f"<p class='ui-dots' style='font-size:{size}'><span>PLST 1</span><span>Normal</span></p>")
    gap = float(_style(page, "#probe .ui-dots", "column-gap").removesuffix("px"))
    assert abs(gap - 0.85 * float(_style(page, "#probe .ui-dots", "font-size").removesuffix("px"))) < 0.3


@pytest.mark.parametrize("width", [360, 673, 1280])
def test_the_words_of_an_apply_choice_stay_clear_of_the_arrow_button(go, width: int) -> None:  # noqa: F811
    page = go("/account", width)
    _scale(page, "browser")
    _put(
        page,
        "<div class='mode-opt'><label class='mode-pick'><input type='radio'><span>Apply</span></label></div>",
    )
    ctl = page.evaluate(
        """() => { const p = document.createElement('i'); p.style.cssText = 'display:block;width:var(--ctl)';
          document.body.append(p); const w = p.getBoundingClientRect().width; p.remove(); return w; }"""
    )
    pads = page.evaluate(
        """() => [...document.querySelectorAll('.mode-pick')].filter((m) => m.getClientRects().length)
          .map((m) => parseFloat(getComputedStyle(m).paddingRight))"""
    )
    assert pads and min(pads) >= ctl + 3, (pads, ctl)


def test_a_switch_that_leaves_the_labels_line_stands_at_the_right(go) -> None:  # noqa: F811
    page = go("/account", 412)
    _scale(page, "browser")
    _put(
        page,
        "<div class='ui-row wide-word' style='width:340px'><span class='lab'>"
        "<b>Notifications for everything</b></span>"
        "<span class='ctl'><label class='switch'><input type='checkbox'><span></span></label></span>"
        "<span class='help'>Some help.</span></div>",
    )
    got = page.evaluate(
        """() => { const r = document.querySelector('#probe .ui-row'),
          c = r.querySelector('.switch').getBoundingClientRect();
          const q = r.getBoundingClientRect(); return [c.left - q.left, q.right - c.right]; }"""
    )
    assert got[1] < got[0], got


@pytest.mark.parametrize("width,mode", [(360, "browser"), (800, "text")])
def test_folder_names_stand_further_apart_than_their_own_lines(go, width: int, mode: str) -> None:  # noqa: F811
    page = go("/decks", width)
    _scale(page, mode)
    names = ("Commander decks for the league", "Budget decks for the kitchen table")
    rows = "".join(f"<label><input type='radio' name='f'><span class='nm'>{n}</span></label>" for n in names)
    _put(
        page,
        f"<div class='mtgbox' style='position:static;width:300px'>"
        f"<div class='tree' style='width:240px'>{rows}</div></div>",
    )
    got = page.evaluate(
        """() => { const n = [...document.querySelectorAll('#probe .nm')], r = document.createRange();
          const tops = n.map((x) => { r.selectNodeContents(x);
            return [...new Set([...r.getClientRects()].map((q) => Math.round(q.top)))]; });
          return {own: tops[0][1] - tops[0][0], apart: tops[1][0] - tops[0][tops[0].length - 1]}; }"""
    )
    assert got["own"] and got["apart"] >= got["own"] * 1.2, got


@pytest.mark.parametrize("mode", ["browser", "text"])
def test_the_picture_place_of_a_recent_deck_stands_in_the_middle(go, mode: str) -> None:  # noqa: F811
    page = go("/", 1280)
    _scale(page, mode)
    got = page.evaluate(
        """() => [...document.querySelectorAll('.home .recent a .cover')].map((c) => {
          const a = c.parentElement, s = getComputedStyle(a), r = a.getBoundingClientRect(),
            q = c.getBoundingClientRect();
          return Math.abs((q.left - r.left - parseFloat(s.paddingLeft)) - (r.right - 
            parseFloat(s.paddingRight) - q.right)); })"""
    )
    if not got:
        _put(
            page,
            "<div class='home'><ul class='recent'><li><a href='#x'><span class='cover'></span>"
            "<span>Deck</span></a></li></ul></div>",
        )
        got = [0 if _style(page, "#probe .cover", "justify-self") == "center" else 99]
    assert max(got) <= 1, got


def test_a_notice_in_the_card_viewer_adds_no_gap_of_its_own(go) -> None:  # noqa: F811
    page = go("/decks/45", 800)
    _put(
        page,
        "<div class='cardview'><div class='info'><p class='notice'>Not sent.</p><div>More</div></div></div>",
    )
    assert [_style(page, "#probe .notice", p) for p in ("margin-top", "margin-bottom")] == ["0px", "0px"]


def test_a_menu_opened_by_a_details_looks_like_every_other_menu(go) -> None:  # noqa: F811
    page = go("/decks", 720)
    svg = "<svg class='i' viewBox='0 0 24 24'></svg>"
    _put(
        page,
        f"<details class='dd' open><summary>More</summary><div class='menu'><a href='#a'>{svg} A</a>"
        f"<button type='button' class='danger'>{svg} Delete…</button></div></details>"
        "<b id='orange' style='color:var(--orange-text)'></b>",
    )
    assert _style(page, "#probe .menu a svg", "color") == _style(page, "#orange", "color")
    assert _style(page, "#probe .menu .danger svg", "color") == _style(page, "#probe .menu .danger", "color")


def test_the_title_of_a_delete_box_is_plain_like_every_other(go) -> None:  # noqa: F811
    page = go("/decks", 1280)
    box = "<div class='mtgbox{}' style='position:static'><div class='bh'><h2>Delete?</h2></div></div>"
    _put(page, box.format(" dangerbox") + box.format(""))
    got = page.locator("#probe h2").evaluate_all("(es) => es.map((e) => getComputedStyle(e).color)")
    assert got[0] == got[1], got


def test_the_name_of_a_card_without_a_picture_does_not_end_in_one_lone_word(go) -> None:  # noqa: F811
    page = go("/decks/45?view=grid", 800)
    page.evaluate(
        "() => { const n = document.querySelector('.deckview .c .ph .nm'); "
        "n.textContent = 'Nezahal, Primal Tide'; n.id = 'nm'; }"
    )
    alone = []
    for room in range(90, 170, 4):
        page.evaluate(
            "(w) => { const n = document.getElementById('nm'); "
            "n.style.cssText = `display:block;width:${w}px`; }",
            room,
        )
        page.wait_for_timeout(40)
        redrawn(page)
        lines = page.locator("#nm").evaluate(
            """(e) => { const r = document.createRange(), out = [], w = document.createTreeWalker(e, 4);
              let t;
              while ((t = w.nextNode())) for (const m of t.data.matchAll(/[^\\s\\u00a0]+/g)) { r.setStart(t,
                m.index); r.setEnd(t, m.index + 1);
                const y = Math.round(r.getBoundingClientRect().top); if (out.length
                  && Math.abs(out[out.length - 1][0] - y) < 5) out[out.length - 1][1]++;
                else out.push([y, 1]); } return out.map((l) => l[1]); }"""
        )
        if lines == [2, 1]:
            alone.append(room)
    assert alone == []


@pytest.mark.parametrize("height", [640, 768, 900, 1400])
def test_the_bar_of_a_proposal_fades_only_words_it_lies_over(go, height: int) -> None:  # noqa: F811
    page = go("/proposals", 1280, height)
    href = page.locator("main a[href^='/proposals/']").first.get_attribute("href")
    open_page(page, page.url.split("/proposals")[0] + str(href))
    seen = []
    for at in (0, 0.5, 0.9, 1):
        page.evaluate(
            """(f) => { const d = document.querySelector('.ui-drawer');
              d.scrollTop = f * (d.scrollHeight - d.clientHeight); }""",
            at,
        )
        page.wait_for_timeout(120)
        seen.append(
            page.evaluate(
                """() => { const c = document.querySelector('.ui-drawer .apply form.guarded .choice');
                  let p = c.previousElementSibling;
                  while (p && !p.getClientRects().length) p = p.previousElementSibling;
                  const s = getComputedStyle(c, '::before'), on = s.content !== 'none';
                  return {on, high: on ? parseFloat(s.height) : 0,
                    under: p ? p.getBoundingClientRect().bottom - c.getBoundingClientRect().top : -99}; }"""
            )
        )
    assert all(s["on"] == (s["under"] > -1) and s["high"] <= 24 for s in seen), seen


def test_a_row_of_a_pick_list_does_not_end_in_one_lone_word(go) -> None:  # noqa: F811
    page = go("/search?q=a", 412)
    _scale(page, "browser")
    alone = []
    for room in range(306, 346, 6):
        page.evaluate(
            """(w) => { document.querySelectorAll('.probe').forEach((n) => n.remove());
              const s = document.createElement('select'); s.className = 'msel probe';
              for (const t of ['Any', 'Budget goblins · moderator']) s.add(new Option(t, t));
              document.querySelector('main').prepend(s); }""",
            room,
        )
        page.wait_for_timeout(80)
        page.locator(".msel-btn").first.click()
        page.evaluate("(w) => { document.querySelector('.msel-list').style.width = w + 'px'; }", room)
        page.wait_for_timeout(120)
        redrawn(page)
        lines = page.locator(".msel-list [role=option]", has_text="moderator").first.evaluate(
            """(e) => { const r = document.createRange(), w = document.createTreeWalker(e, 4), out = [];
              let t;
              while ((t = w.nextNode())) for (const m of t.data.matchAll(/[^\\s\\u00a0]+/g)) {
                r.setStart(t, m.index); r.setEnd(t, m.index + 1);
                const y = Math.round(r.getBoundingClientRect().top), l = out[out.length - 1];
                if (l && Math.abs(l[0] - y) < 5) l[1].push(m[0]); else out.push([y, [m[0]]]); }
              return out.map((l) => l[1].join(' ')); }"""
        )
        if len(lines) == 2 and lines[1] == "moderator":
            alone.append((room, lines))
        page.keyboard.press("Escape")
    assert alone == []
