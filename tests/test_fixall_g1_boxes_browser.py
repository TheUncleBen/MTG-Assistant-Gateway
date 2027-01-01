from __future__ import annotations

import pytest

from .test_popup_layout_browser import _scale, go, pages  # noqa: F401
from .waits import quiet, redrawn, still

OPEN_FORMATS = """() => {
  MtgBox.openElement(document.getElementById('newpkg'));
  document.querySelector('.mtgbox-scrim .pickm').open = true;
}"""
FORMATS = """() => {
  const box = document.querySelector('.mtgbox-scrim .mtgbox'), pop = box.querySelector('.pickm-pop');
  const pad = (e) => parseFloat(getComputedStyle(e).paddingLeft);
  return {flow: box.classList.contains('flow'), high: pop.clientHeight, all: pop.scrollHeight,
    more: pop.classList.contains('more-end'),
    fade: ((s) => s.content !== 'none' && s.display !== 'inline' ? parseFloat(s.height) : 0)(
      getComputedStyle(pop, '::after')),
    rolls: ((b) => b.scrollHeight - b.clientHeight)(box.querySelector('.body')),
    wide: [...pop.querySelectorAll('label')].filter((l) => l.scrollWidth > l.clientWidth + 1
      || l.getBoundingClientRect().right > pop.getBoundingClientRect().right + 1).map((l) =>
        l.textContent.trim()),
    button: pad(box.querySelector('.pickm > summary')),
    field: pad(box.querySelector('input[type=text], input:not([type])'))};
}"""
LONG = "Your binder is not empty and this title is long enough to wrap a few times over"
TALL = """([title, n]) => {
  const d = document.createElement('div');
  for (let i = 0; i < n; i++) {
    const p = document.createElement('p');
    p.textContent = 'Line ' + i + ' of a body text that goes on for some words';
    d.append(p);
  }
  MtgBox.open({title, body: d});
}"""
STRIP = """(by) => {
  const box = document.querySelector('.mtgbox-scrim .mtgbox'), hold = box.querySelector(':scope > .bxhold');
  box.scrollTop = by;
  return new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(() => {
    const s = getComputedStyle(hold), over = getComputedStyle(hold, '::before');
    const r = document.createRange(), top = box.getBoundingClientRect().top;
    const x = hold.firstElementChild.getBoundingClientRect();
    r.selectNodeContents(box.querySelector('h2'));
    const probe = document.createElement('i');
    probe.style.cssText = 'position:absolute;visibility:hidden;width:var(--gone);height:var(--strip)';
    hold.append(probe);
    const gone = probe.offsetWidth, strip = probe.offsetHeight;
    probe.remove();
    const from = strip - gone, cut = [];
    for (const q of r.getClientRects()) {
      const a = q.top - top + q.height * .2, b = q.bottom - top - q.height * .25;
      if (q.width > 2 && gone > 0 && from > 2 && a < from - 2 && b > from + 2) cut.push([a, b, from]);
    }
    done({at: box.scrollTop, gone, strip, cut, x: x.top});
  })));
}"""


@pytest.mark.parametrize(
    "width,mode", [(360, "browser"), (412, "text"), (600, "browser"), (884, "text"), (1280, "browser")]
)
def test_a_list_in_a_scrolling_box_shows_every_row_whole(go, width: int, mode: str) -> None:  # noqa: F811
    page = go("/decks", width)
    _scale(page, mode)
    page.evaluate(OPEN_FORMATS)
    quiet(page)
    redrawn(page)
    got = page.evaluate(FORMATS)
    assert got["wide"] == [], got
    assert got["button"] == pytest.approx(got["field"], abs=0.5), got
    assert got["flow"] or got["rolls"] > 1, got
    assert got["all"] <= got["high"] + 1, got


@pytest.mark.parametrize("width", [720, 1280])
def test_a_list_that_scrolls_in_a_box_fades_at_the_end_that_goes_on(go, width: int) -> None:  # noqa: F811
    page = go("/decks", width, 1600)
    page.evaluate(OPEN_FORMATS)
    quiet(page)
    redrawn(page)
    got = page.evaluate(FORMATS)
    assert got["all"] > got["high"] + 1, got
    assert got["more"] and 16 <= got["fade"] <= 24.5, got
    page.evaluate(
        "() => { const p = document.querySelector('.mtgbox-scrim .pickm-pop'); p.scrollTop = 1e5; }"
    )
    redrawn(page)
    end = page.evaluate(FORMATS)
    assert not end["more"], end


@pytest.mark.parametrize("width,mode", [(360, "browser"), (673, "browser"), (412, "text")])
def test_the_strip_of_the_x_never_cuts_a_title_line_through(go, width: int, mode: str) -> None:  # noqa: F811
    page = go("/decks", width, 420)
    _scale(page, mode)
    page.evaluate(TALL, [LONG, 14])
    quiet(page)
    redrawn(page)
    seen = [page.evaluate(STRIP, by) for by in range(4, 150, 8)]
    assert seen[-1]["at"] > 100 and seen[-1]["gone"] > 0, seen[-1]
    assert [s for s in seen if s["cut"]] == []
    assert len({round(s["x"]) for s in seen}) == 1, seen


def test_a_box_opened_again_shows_its_title(go) -> None:  # noqa: F811
    page = go("/decks", 360, 560)
    _scale(page, "browser")
    cut = """() => { const b = document.getElementById('newpkg').querySelector('.bxhold')
      || document.querySelector('.mtgbox-scrim .bxhold');
      return [b.closest('.mtgbox').scrollTop,
        parseFloat(getComputedStyle(b).getPropertyValue('--cut')) || 0]; }"""
    page.evaluate("() => { MtgBox.openElement(document.getElementById('newpkg')); }")
    quiet(page)
    page.evaluate("() => { document.querySelector('.mtgbox-scrim .mtgbox').scrollTop = 200; }")
    redrawn(page)
    assert page.evaluate(cut)[1] > 0
    page.evaluate("() => MtgBox.close()")
    quiet(page)
    page.evaluate("() => { MtgBox.openElement(document.getElementById('newpkg')); }")
    quiet(page)
    redrawn(page)
    top, kept = page.evaluate(cut)
    assert kept <= top + 0.5, (top, kept)


def test_the_only_button_one_can_see_has_its_own_width(go) -> None:  # noqa: F811
    page = go("/decks", 360)
    got = page.evaluate(
        """() => { const off = MtgBox.button('Add', 'primary', null), no = MtgBox.button('Cancel', 'btn',
          null);
          off.hidden = true;
          const b = MtgBox.open({title: 'Add from a scan', body: document.createElement('p'), actions: [no,
            off]});
          const r = no.getBoundingClientRect(), p = no.parentElement.getBoundingClientRect();
          return [r.width, p.width, p.right - r.right]; }"""
    )
    assert got[0] < got[1] * 0.6 and abs(got[2]) <= 1.5, got


RING = """(sel) => { const e = document.querySelector(sel); e.focus();
  const c = getComputedStyle(e); return [document.activeElement === e, parseFloat(c.outlineOffset),
    c.outlineStyle]; }"""


def test_focus_rings_of_menu_rows_and_the_x_are_drawn_inside(go) -> None:  # noqa: F811
    page = go("/decks", 673)
    page.keyboard.press("Tab")
    page.evaluate("() => document.querySelector('.deck .kebab').click()")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowUp")
    row = page.evaluate(
        "() => { const c = getComputedStyle(document.activeElement);"
        " return [!!document.activeElement.closest('.ctxmenu'), parseFloat(c.outlineOffset), "
        "c.outlineStyle]; }"
    )
    assert row[0] and row[2] != "none" and row[1] <= -2, row
    page.keyboard.press("Escape")
    quiet(page)
    page.evaluate(TALL, ["Proposals for this deck", 3])
    quiet(page)
    page.keyboard.press("Tab")
    page.keyboard.press("Shift+Tab")
    got = page.evaluate(RING, ".mtgbox-scrim .bx")
    assert got[0] and got[1] <= -2, got


def test_a_red_row_keeps_the_ground_of_its_menu(go) -> None:  # noqa: F811
    page = go("/decks", 1280)
    page.evaluate("() => document.querySelector('.deck .kebab').click()")
    red = page.locator(".ctxmenu .danger").first
    red.scroll_into_view_if_needed()
    red.hover()
    quiet(page)
    ground = (
        "(e) => [getComputedStyle(e).backgroundColor, getComputedStyle(e.closest('.menu')).backgroundColor]"
    )
    row, menu = red.evaluate(ground)
    assert row in (menu, "rgba(0, 0, 0, 0)"), (row, menu)


@pytest.mark.parametrize("mode", [None, "browser"])
def test_the_name_in_a_card_menu_is_as_large_as_its_rows(go, mode: str | None) -> None:  # noqa: F811
    page = go("/decks/45?view=grid", 800)
    _scale(page, mode)
    page.evaluate(
        "() => document.querySelector('.deckview .c').dispatchEvent(new MouseEvent('contextmenu', "
        "{bubbles: true, cancelable: true, clientX: 200, clientY: 300}))"
    )
    page.locator(".ctxmenu .head").first.wait_for()
    head, row = page.evaluate(
        "() => ['.ctxmenu .head', '.ctxmenu [role=menuitem]'].map((q) =>"
        " parseFloat(getComputedStyle(document.querySelector(q)).fontSize))"
    )
    assert head == pytest.approx(row, abs=0.2), (head, row)


@pytest.mark.parametrize("mode", [None, "text", "browser"])
def test_no_fade_of_a_text_area_is_higher_than_24_pixels(go, mode: str | None) -> None:  # noqa: F811
    page = go("/decks", 720)
    _scale(page, mode)
    got = page.evaluate(
        """() => { const d = document.createElement('div'); d.className = 'ui-tafade more-end more-right';
          d.append(document.createElement('textarea')); document.querySelector('main').append(d);
          return [parseFloat(getComputedStyle(d, '::after').height), parseFloat(getComputedStyle(d,
            '::before').width)]; }"""
    )
    assert max(got) <= 24.5 and min(got) > 10, got


def test_the_fault_of_a_pick_list_stands_under_its_button(go) -> None:  # noqa: F811
    page = go("/decks", 1280)
    page.evaluate(
        """() => { const s = document.createElement('select'); s.className = 'msel'; s.id = 'deckpick';
          s.add(new Option('Choose a deck', '')); s.add(new Option('Aesi', '1'));
          window.__b = window.MtgBox.open({title: 'Add to deck', body: s, actions: []}); }"""
    )
    still(page)
    page.evaluate("() => window.__b.fieldError(document.getElementById('deckpick'), 'Choose a deck first.')")
    got = page.evaluate(
        """() => { const s = document.getElementById('deckpick'), b = s.nextElementSibling;
          const e = s.parentElement.querySelector('.field-err');
          return [e.getBoundingClientRect().top - b.getBoundingClientRect().bottom,
            b.matches('.msel-btn')]; }"""
    )
    assert got[0] >= 0 and got[1], got
