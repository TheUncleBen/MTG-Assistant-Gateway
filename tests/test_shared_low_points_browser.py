from __future__ import annotations

import pytest

from .test_fix_pass_browser import _contrast
from .test_look_points_browser import site, visit
from .waits import redrawn, resize, settled

pytest.importorskip("playwright")

__all__ = ["site", "visit"]

FAULTS: dict[str, tuple[str, str]] = {
    "a time has the size of the words around it": (
        "/account /admin/users /admin/activity /history",
        """[...document.querySelectorAll('main time.ui-when')].filter((t) => t.getClientRects().length)
          .filter((t) => getComputedStyle(t).fontSize !== getComputedStyle(t.parentElement).fontSize)
          .map((t) => t.textContent)""",
    ),
    "a line of facts ends with its dot and never starts with one": (
        "/reports /collection?view=list /proposals /history /watchlist",
        """[...document.querySelectorAll('main .ui-dots')].filter((d) => d.checkVisibility())
          .flatMap((d) => [...d.children].filter((c) => c.checkVisibility()).filter((c, i, all) =>
            getComputedStyle(c, '::before').content.includes('·') ||
            (i < all.length - 1 && !all[i + 1].matches('.ui-cap, .ui-chip, .ui-lbl, .btn') &&
              !all[i + 1].querySelector(':scope > :is(.ui-cap, .ui-chip, .ui-lbl, .btn)') &&
              c.nextElementSibling === all[i + 1] && !getComputedStyle(c, '::after').content.includes('·'))))
          .map((c) => c.textContent)""",
    ),
    "a heading bar shows all of its words or none": (
        "/history /reports /proposals /admin/users /collection?view=list",
        """[...document.querySelectorAll('main .ui-table .th')].map((h) => [...h.querySelectorAll('.cel')]
            .filter((c) => c.textContent.trim()).map((c) => c.checkVisibility()))
          .filter((c) => c.some(Boolean) && !c.every(Boolean)).map((c) => c.join())""",
    ),
    "a tile's icon is level with its label": (
        "/history /reports /admin",
        """[...document.querySelectorAll('.wdg .lab')].filter((l) => l.checkVisibility())
          .filter((l) => l.querySelector('svg'))
          .map((l) => { const s = l.querySelector('svg').getBoundingClientRect(), g = document.createRange();
            g.selectNodeContents(l.querySelector('.t')); const t = g.getClientRects()[0];
            return [l.textContent.trim(), (s.top + s.bottom - t.top - t.bottom) / 2]; })
          .filter((x) => Math.abs(x[1]) > 2).map((x) => x.join(' '))""",
    ),
    "a short summary shares its icon's line when it fits": (
        "/admin /admin/models /admin/activity /history",
        """[...document.querySelectorAll('.glance-lbl:not(.long)')].filter((l) => l.checkVisibility())
          .filter((l) => l.querySelector('span').getBoundingClientRect().top >=
            l.querySelector('svg').getBoundingClientRect().bottom - 2).map((l) => l.textContent)""",
    ),
    "the opening of more is one shape": (
        "/reports /history /account /admin/models",
        """[...document.querySelectorAll('main .disc')].filter((d) => d.checkVisibility())
          .map((d) => getComputedStyle(d).paddingLeft)
          .filter((p) => p !== Math.min(parseFloat(getComputedStyle(document.documentElement).fontSize),
            innerWidth * .09) + 'px')""",
    ),
    "a dates full text names the month": (
        "/account /admin/users /history",
        """[...document.querySelectorAll('main time')].flatMap((t) => [t.textContent, t.title])
          .filter((t) => /\\d{4}-\\d{2}-\\d{2}/.test(t))""",
    ),
}
PLACES = [(kind, path) for kind, (paths, _) in FAULTS.items() for path in paths.split()]


@pytest.mark.parametrize(("kind", "path"), PLACES)
def test_the_shared_parts_keep_their_look(visit, kind: str, path: str) -> None:
    for width, text in ((360, 1), (360, 2), (1280, 2)):
        page = visit(path, width, text, touch=width < 900)
        assert page.evaluate(f"() => {FAULTS[kind][1]}") == [], (kind, path, width, text)
        page.context.close()


OPEN = """(o) => { const d = document.createElement('div');
  d.id = 'probe';
  d.innerHTML = o.body || '<p>One sentence.</p>';
  const look = (i) => (o.looks || [])[i] || 'btn';
  window.MtgBox.open({ title: o.title || 'A box', body: d, wide: o.wide,
    actions: (o.keys || ['Close']).map((k, i) => window.MtgBox.button(k, look(i))) }); }"""


def _box(visit, width: int, text: float = 1, **what):
    page = visit("/decks", width, text, touch=width < 900)
    page.evaluate(OPEN, what)
    settled(page)
    redrawn(page)
    return page


@pytest.mark.parametrize(("width", "text"), [(360, 1), (360, 2), (412, 1), (1280, 1)])
def test_a_boxs_only_button_stands_at_the_right_at_its_own_width(visit, width: int, text: float) -> None:
    page = _box(visit, width, text)
    room = page.evaluate(
        """() => { const a = document.querySelector('.mtgbox:has(#probe) .acts'), b = a.firstElementChild;
          const g = document.createRange(); g.selectNodeContents(b);
          const r = b.getBoundingClientRect(), s = getComputedStyle(b);
          return [a.getBoundingClientRect().right - r.right, r.width - g.getBoundingClientRect().width -
            parseFloat(s.paddingLeft) - parseFloat(s.paddingRight)]; }"""
    )
    assert max(room) <= 3, room


@pytest.mark.parametrize("look", ["primary", "danger"])
def test_a_boxs_focused_main_button_shows_a_ring_on_a_phone(visit, look: str) -> None:
    page = _box(visit, 360, keys=["Cancel", "Do it"], looks=["btn", look])
    ring = page.evaluate(
        """() => { const b = [...document.querySelectorAll('.mtgbox:has(#probe) .acts button')].at(-1);
          b.focus({ focusVisible: true }); const s = getComputedStyle(b);
          return [s.outlineStyle, s.outlineColor === s.color, parseFloat(s.outlineOffset) < 0]; }"""
    )
    assert ring[0] != "none" and ring[1:] == [True, True], ring


@pytest.mark.parametrize("width", [360, 412])
def test_a_boxs_title_ends_where_its_text_ends(visit, width: int) -> None:
    over = []
    for words in (
        "Delete the category Enchantments",
        "Move the deck to another folder",
        "Price alert for this card",
    ):
        page = _box(visit, width, 2, title=words)
        over.append(
            page.evaluate(
                """() => { const g = document.createRange();
                  g.selectNodeContents(document.querySelector('.mtgbox:has(#probe) .bh h2'));
                  const p = document.querySelector('.mtgbox:has(#probe) .body p').getBoundingClientRect();
                  return Math.max(...[...g.getClientRects()].map((r) => r.right)) - p.right; }"""
            )
        )
        page.context.close()
    assert max(over) <= 1, over


@pytest.mark.parametrize("width", [412, 1280])
def test_a_title_keeps_the_words_before_a_colon_together(visit, width: int) -> None:
    page = _box(visit, width, title="Price alert: Asmoranomardicadaistinaculdacar")
    tops = page.evaluate(
        """() => { const h = document.querySelector('.mtgbox:has(#probe) .bh h2'), out = [];
          const w = document.createTreeWalker(h, NodeFilter.SHOW_TEXT);
          for (let n; (n = w.nextNode());) for (const m of n.data.matchAll(/Price|alert:/g)) {
            const g = document.createRange(); g.setStart(n, m.index); g.setEnd(n, m.index + m[0].length);
            out.push(Math.round(g.getBoundingClientRect().top)); }
          return out; }"""
    )
    assert len(tops) == 2 and tops[0] == tops[1], tops


def test_a_folder_list_in_a_box_has_even_rows_and_no_scroll_of_its_own(visit) -> None:
    rows = "".join(
        f"<label><input type='radio' name='f'><span class='nm'>Folder {i}</span></label>" for i in range(14)
    )
    page = _box(visit, 360, body=f"<div class='tree'>{rows}</div>")
    got = page.evaluate(
        """() => { const l = [...document.querySelectorAll('.mtgbox:has(#probe) .tree label')]
            .map((e) => e.getBoundingClientRect());
          return l[1].top - l[0].top; }"""
    )
    assert got <= 46, got
    page = _box(visit, 360, 2, body=f"<div class='tree'>{rows}</div>")
    assert page.evaluate(
        """() => { const t = document.querySelector('.mtgbox:has(#probe) .tree');
          const l = t.querySelector('label');
          const i = l.querySelector('input').getBoundingClientRect(),
            n = l.querySelector('.nm').getBoundingClientRect();
          return [t.scrollHeight - t.clientHeight <= 1, n.top < i.bottom && n.left > i.left]; }"""
    ) == [True, True]


def test_two_sentences_in_a_box_stand_apart_and_nothing_is_drawn_below_them(visit) -> None:
    page = _box(visit, 1280, body="<div><div class='stack'><p>One.</p><p>Two.</p></div></div>")
    assert page.evaluate(
        """() => { const p = [...document.querySelectorAll('.mtgbox:has(#probe)   .body p')]
            .map((e) => e.getBoundingClientRect());
          return p[1].top - p[0].bottom; }"""
    ) == pytest.approx(7, abs=1)
    foot = """() => { const s = getComputedStyle(document.querySelector('.mtgbox:has(#probe) .body'));
      return [s.backgroundImage, s.maskImage]; }"""
    assert page.evaluate(foot) == ["none", "none"]


def test_the_question_before_an_undo_is_as_high_as_its_words(visit) -> None:
    heights = []
    for wide in ("brief", True):
        page = _box(visit, 360, wide=wide)
        heights.append(page.evaluate("() => document.querySelector('.mtgbox:has(#probe)').offsetHeight"))
    assert heights[0] < 300 < heights[1], heights


@pytest.mark.parametrize("text", [1, 2])
def test_a_short_messages_x_is_whole_and_level_with_its_words(visit, text: float) -> None:
    page = visit("/decks", 360, text)
    got = page.evaluate(
        """() => { const t = document.createElement('div'); t.className = 'toast show';
          t.innerHTML = '<span>Name copied.</span><button type="button" class="close icon-only">' +
            '<svg class="i" viewBox="0 0 24 24"></svg></button>';
          document.body.append(t);
          const b = t.getBoundingClientRect(), x = t.lastChild.getBoundingClientRect(),
            w = t.firstChild.getBoundingClientRect();
          return [x.top - b.top, b.bottom - x.bottom, Math.abs(x.top + x.bottom - w.top - w.bottom) / 2,
            Math.abs(x.width - x.height)]; }"""
    )
    assert min(got[:2]) >= 0 and max(got[2:]) <= 2, got


@pytest.mark.parametrize(("path", "width"), [("/lists/btags", 1280), ("/reports", 360)])
def test_the_chosen_part_of_a_switch_stays_whole(visit, path: str, width: int) -> None:
    page = visit(path, width, 2, touch=width < 900)
    for height in (800, 600, 800):
        resize(page, {"width": width, "height": height})
        redrawn(page)
    out = page.evaluate(
        """() => { const c = document.querySelector('main .hubseg [aria-current]'), s = c.closest('.hubseg');
          const a = c.getBoundingClientRect(), b = s.getBoundingClientRect();
          return Math.max(b.left - a.left, a.right - b.right); }"""
    )
    assert out <= 1, out


def test_the_group_words_of_the_more_menu_start_where_its_rows_start(visit) -> None:
    page = visit("/decks", 360)
    page.locator(".tabbar details.more summary").click()
    settled(page)
    lefts = page.evaluate(
        """() => { const at = (e) => { const g = document.createRange(); g.selectNodeContents(e);
            return g.getBoundingClientRect().left; };
          const m = document.querySelector('.tabbar .menu.sheet');
          return [...m.querySelectorAll('.head')].filter((h) => h.checkVisibility()).map(at)
            .map((x) => Math.round(x - m.getBoundingClientRect().left)); }"""
    )
    assert lefts and max(lefts) <= 24, lefts


def test_the_keys_of_the_shortcuts_box_leave_one_edge_for_their_words(visit) -> None:
    page = visit("/decks", 1280, touch=False)
    page.keyboard.press("Shift+?")
    page.locator(".mtgbox dl.keys").wait_for()
    lefts = page.evaluate(
        "() => [...new Set([...document.querySelectorAll('.mtgbox dl.keys dd')]"
        ".map((d) => Math.round(d.getBoundingClientRect().left)))]"
    )
    assert len(lefts) == 1, lefts


@pytest.mark.parametrize("path", ["/cards?q=s", "/collection?view=grid"])
@pytest.mark.parametrize("width", [600, 673, 800, 884])
def test_a_card_grid_starts_at_the_pages_left_edge(visit, path: str, width: int) -> None:
    page = visit(path, width)
    gap = page.evaluate(
        """() => { const g = [...document.querySelectorAll('main .cardgrid')]
            .find((e) => e.checkVisibility());
          return g.firstElementChild.getBoundingClientRect().left - g.getBoundingClientRect().left; }"""
    )
    assert abs(gap) <= 1, gap


@pytest.mark.parametrize("text", [1, 2])
def test_a_very_long_name_in_an_empty_picture_place_is_never_broken(visit, text: float) -> None:
    page = visit("/watchlist", 412, text)
    page.evaluate(
        """() => { document.querySelector('.w-t .thumb').innerHTML =
          "<span class='ph'>Asmoranomardicadaistinaculdacar</span>"; }"""
    )
    page.wait_for_function(
        """() => { const p = document.querySelector('.w-t .thumb .ph'), g = document.createRange();
          p.scrollIntoView({ block: 'center' }); g.selectNodeContents(p);
          return g.getClientRects().length === 1; }""",
        timeout=5000,
    )


def test_a_wide_menu_stays_in_a_window_with_a_scroll_bar(visit) -> None:
    page = visit("/admin/models", 1280, touch=False)
    left = page.evaluate(
        """() => { document.documentElement.style.width = '305px';
          Object.defineProperty(document.documentElement, 'clientWidth', { value: 305 });
          const d = document.createElement('details'); d.className = 'dd';
          d.style.cssText = 'position:fixed;left:12px;top:80px';
          d.innerHTML = "<summary>More</summary><div class='menu' style='width:304px;max-width:304px;left:0'>"
            +
            '<a href="#">One</a></div>';
          document.body.append(d); d.open = true;
          return new Promise((r) => setTimeout(() => {
            const m = d.lastChild.getBoundingClientRect(); r([m.left, m.right]); }, 200)); }"""
    )
    assert left[0] >= 7.5 and left[1] <= 297.5, left


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_every_line_of_a_chart_stands_out_from_its_panel(visit, theme: str) -> None:
    page = visit("/decks", 1280, touch=False)
    colors = page.evaluate(
        """(t) => { document.documentElement.dataset.theme = t; const d = document.createElement('div');
          d.innerHTML = ['s1', 's4'].map((s) => `<span class='legend'><i class='${s}'></i></span>`).join('');
          document.querySelector('main').append(d);
          const look = (e) => getComputedStyle(e).backgroundColor, p = document.createElement('div');
          p.className = 'ui-card'; d.append(p);
          return [look(p), look(d.querySelector('.s4'))]; }""",
        theme,
    )
    assert _contrast(*colors) >= 3, colors


def test_an_alerts_name_has_the_whole_row_on_a_narrow_phone_at_large_text(visit) -> None:
    page = visit("/decks", 360, 2)
    page.locator("a.bell").locator("visible=true").first.click()
    page.locator(".mtgbox-scrim.in .al-row .al-title").first.wait_for()
    settled(page)
    rows = page.evaluate(
        """() => [...document.querySelectorAll('.mtgbox-scrim.in .al-row')].map((r) => {
          const at = (s) => r.querySelector(s).getBoundingClientRect(), g = document.createRange();
          g.selectNodeContents(r.querySelector('.al-type'));
          const w = g.getClientRects()[0], d = r.querySelector('.al-dot');
          return [at('.al-title').top >= at('.al-ic').bottom - 1,
            at('.al-title').width >= r.clientWidth * 0.8,
            !d || at('.al-dot').right <= w.left]; })"""
    )
    assert rows and all(all(r) for r in rows), rows


def test_the_edge_of_the_field_in_hand_stands_out(visit) -> None:
    page = visit("/lists/custom?new=1", 1280, touch=False)
    page.locator("input#f-n").focus()
    looks = page.evaluate(
        """() => { const s = getComputedStyle(document.activeElement);
          return [s.borderTopColor, s.backgroundColor]; }"""
    )
    assert _contrast(*looks) >= 3, looks


@pytest.mark.parametrize(
    ("path", "press", "width", "text"),
    [("/decks/42/export", "", 360, 1), ("/collection", "Add cards", 600, 2)],
)
def test_tabs_that_almost_fit_stay_on_one_line(visit, path: str, press: str, width: int, text: float) -> None:
    page = visit(path, width, text)
    if press:
        page.locator(f"main :is(button, a, summary):visible:has-text('{press}')").first.click()
    tabs = page.locator(".mtgbox-scrim.in [role=tablist]").first
    tabs.wait_for()
    settled(page)
    redrawn(page)
    got = tabs.evaluate(
        """(n) => { const k = [...n.children].map((e) => e.getBoundingClientRect());
          const tops = k.map((r) => r.top);
          return [Math.max(...tops) - Math.min(...tops), n.scrollWidth - n.clientWidth]; }"""
    )
    assert max(got) <= 1, got


def test_the_more_menu_stands_clear_above_its_button_at_large_text(visit) -> None:
    page = visit("/", 360, 2)
    page.locator(".tabbar details.more > summary").click()
    settled(page)
    gap = page.evaluate(
        """() => { const at = (q) => document.querySelector(q).getBoundingClientRect();
          return at('.tabbar').top - at('.tabbar details.more .menu').bottom; }"""
    )
    assert gap >= 1, gap


def test_a_very_long_name_wraps_beside_the_close_button_of_the_viewer(visit) -> None:
    page = visit("/collection?view=grid", 360, 2)
    page.locator(".cardgrid > li .pic").first.click()
    page.locator("#cardview-title").wait_for()
    page.evaluate(
        "() => { document.querySelector('#cardview-title').textContent = 'Asmoranomardicadaistinaculdacar'; }"
    )
    settled(page)
    redrawn(page)
    over = page.evaluate(
        """() => { const r = document.createRange();
          r.selectNodeContents(document.querySelector('#cardview-title'));
          const x = [...document.querySelectorAll('.cardview .close')].find((e) => e.checkVisibility());
          const ends = [...r.getClientRects()].map((q) => q.right);
          return Math.max(...ends) - x.getBoundingClientRect().left; }"""
    )
    assert over <= 0, over


def test_small_binder_cards_leave_room_for_their_buttons_at_large_text(visit) -> None:
    page = visit("/collection?view=grid", 600, 2, size="s")
    settled(page)
    redrawn(page)
    got = page.evaluate(
        """() => { const end = (e) => e.getBoundingClientRect().right;
          const cards = [...document.querySelectorAll('.collgrid > li')];
          return [document.documentElement.scrollWidth - innerWidth,
            ...cards.map((c) => end(c.querySelector('.ui-step')) - end(c))]; }"""
    )
    assert max(got) <= 1, got


def test_the_dot_after_a_fact_of_two_lines_follows_its_last_word(visit) -> None:
    page = visit("/proposals", 1280, 1)
    got = page.evaluate(
        """() => { const p = document.createElement('div');
          p.innerHTML = '<span class="ui-dots balanced"><span>10 from Claude</span><span>old</span></span>';
          document.querySelector('main').prepend(p);
          const s = getComputedStyle(p.querySelector('.ui-dots > span'), '::after');
          return [s.position, s.display]; }"""
    )
    assert got == ["static", "inline-block"], got


def test_the_tabs_of_a_page_can_be_read_without_scripts(site) -> None:
    server, sid, browser = site
    ctx = browser.new_context(viewport={"width": 360, "height": 800}, java_script_enabled=False)
    ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
    page = ctx.new_page()
    page.goto(f"{server.base}/lists/btags", wait_until="domcontentloaded")
    tabs = page.locator(".hubseg a")
    boxes = [a.bounding_box() for a in tabs.all()]
    cut = [a.evaluate("(e) => e.scrollWidth - e.clientWidth") for a in tabs.all()]
    ctx.close()
    assert len(boxes) > 2 and max(cut) <= 0, cut
