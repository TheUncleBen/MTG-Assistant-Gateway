from __future__ import annotations

import re

import pytest

from . import test_overflow_sweep_browser as over
from . import test_site_checks_browser as site
from . import ui_popups as U
from .test_editor_browser import PNG
from .test_lists_page import WHO
from .test_lists_page import _seed as seed_lists
from .test_scan_browser import _chromium_path
from .waits import open_page, poll, quiet, redrawn, resize, settled, sized

LONG_ERROR = "The gateway sent an answer this page could not read. Reload the page and try once more."
LONG_WORD = "Archiveddecksnolongerplayedbutkeptforreference"
SCALES = (None, "text", "browser")

LINES = """(e) => { const r = document.createRange(); r.selectNodeContents(e);
  return [...r.getClientRects()].filter((q) => q.width > 2)
    .map((q) => [q.left, q.top, q.right, q.bottom]); }"""
RECT = "(e) => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; }"
CUT = """(sel) => [...document.querySelectorAll(sel)].filter((e) => e.getClientRects().length)
  .filter((e) => e.scrollHeight > e.clientHeight + 1 || e.scrollWidth > e.clientWidth + 1)
  .map((e) => [e.textContent.trim().slice(0, 40), e.clientWidth, e.scrollWidth, e.clientHeight,
    e.scrollHeight])"""


@pytest.fixture(scope="module")
def pages(tmp_path_factory):
    from playwright.sync_api import sync_playwright

    fx = over.server
    make = fx._get_wrapped_function() if hasattr(fx, "_get_wrapped_function") else fx.__wrapped__
    gen = make(tmp_path_factory.mktemp("popups"))
    s = next(gen)
    try:
        with U.pictured(s):
            sid, _ = over._seed(s)
            U.furnish(s)
            seed_lists(s.ark)
            a = s.ark.account
            a.templates[WHO][0]["name"] = "Card-draw 2 for 1"
            a.templates[WHO][1]["name"] = "Two-drop creatures"
            a.tags[WHO] = [
                {"id": 21, "name": "Must-cut", "color": "#ff4d4f"},
                {"id": 22, "name": "Win-more", "color": "#40a9ff"},
            ]
            a.customs[WHO][0]["frontName"] = "Grizzled-Mentor of 3 Bears"
            s.app.state.gateway.decks.archidekt_budget.per_window = 100000
            exe = _chromium_path()
            with sync_playwright() as p:
                browser = p.chromium.launch(
                    args=["--no-sandbox"], **({"executable_path": exe} if exe else {})
                )
                opened = []

                def go(path: str, width: int = 360, height: int = 800):
                    ctx = browser.new_context(
                        viewport={"width": width, "height": height},
                        has_touch=width < 900,
                        reduced_motion="reduce",
                        service_workers="block",
                    )
                    opened.append(ctx)
                    ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": s.base}])
                    ctx.route(
                        re.compile(r"https://cards\.scryfall\.io/.*"),
                        lambda r: r.fulfill(status=200, content_type="image/png", body=PNG),
                    )
                    page = ctx.new_page()
                    page.set_default_timeout(10_000)
                    open_page(page, s.base + path)
                    redrawn(page)
                    page.evaluate(U.LIB)
                    return page

                go.opened = opened
                yield go
                browser.close()
    finally:
        next(gen, None)


@pytest.fixture
def go(pages):
    yield pages
    while pages.opened:
        pages.opened.pop().close()


def _scale(page, mode: str | None) -> None:
    if mode:
        page.evaluate("(m) => window.__pp.setScale(m, 2)", mode)
    redrawn(page)
    settled(page)


def _inside(inner: list[float], outer: list[float]) -> bool:
    return inner[1] >= outer[1] - 1 and inner[3] <= outer[3] + 1


OK_TEXTS = """() => {
  const box = document.querySelector('.mtgbox.in-scrim');
  if (!box) return null;
  const said = [...box.attributes].filter((a) => /^data-ok(-edit|-new)?$/.test(a.name)).map((a) => a.value);
  const btn = [...box.querySelectorAll('.acts button[type=submit]')].pop();
  return { said, title: box.querySelector('h2').textContent.replace(/\\s+/g, ' ').trim(),
    button: btn ? btn.textContent.replace(/\\s+/g, ' ').trim() : '' };
}"""


@pytest.mark.parametrize(
    "path", ["/lists/btags", "/lists/tags", "/lists/templates", "/lists/defaults", "/lists/custom"]
)
def test_every_dialog_of_a_list_names_only_the_row_it_was_opened_from(go, path: str) -> None:
    page = go(path, 412)
    rows = page.locator(".lp .tr[data-row]")
    names = [
        rows.nth(i).locator(".title, .t").first.inner_text().strip() for i in range(min(2, rows.count()))
    ]
    assert names
    seen = 0
    for _ in range(2):
        for i in range(len(names)):
            page.evaluate("(i) => document.querySelectorAll('.lp .tr[data-row] .kebab')[i].click()", i)
            words = page.locator(".ctxmenu [role=menuitem]").all_inner_texts()
            page.keyboard.press("Escape")
            quiet(page)
            for word in [w.strip() for w in words if "…" in w]:
                page.evaluate("(i) => document.querySelectorAll('.lp .tr[data-row] .kebab')[i].click()", i)
                page.locator(".ctxmenu [role=menuitem]").filter(has_text=word).first.click()
                quiet(page)
                redrawn(page)
                got = page.evaluate(OK_TEXTS)
                if got:
                    seen += 1
                    assert got["button"], (path, word, got)
                if got and got["said"]:
                    named = re.findall("“([^”]*)”", got["title"])
                    fits = {t.replace("{name}", named[0] if named else "") for t in got["said"]}
                    assert got["button"] in fits, (path, word, got)
                page.keyboard.press("Escape")
                page.locator(".mtgbox-scrim").wait_for(state="detached")
    assert seen


def test_the_delete_button_changes_its_name_and_keeps_its_icon(go) -> None:
    page = go("/lists/tags")
    ok = page.locator("#tag-del .acts button[type=submit]")
    ok.evaluate(
        """(b) => {
          const icon = b.querySelector('svg');
          if (icon) icon.insertAdjacentHTML('afterbegin', '<title>Bin</title>');
          else b.insertAdjacentHTML('afterbegin', '<svg><title>Bin</title></svg>');
        }"""
    )
    for row, name in ((0, "Must-cut"), (1, "Win-more"), (0, "Must-cut")):
        page.evaluate("(i) => document.querySelectorAll('.lp .tr[data-row] .kebab')[i].click()", row)
        page.locator(".ctxmenu [role=menuitem]", has_text="Delete").click()
        quiet(page)
        redrawn(page)
        assert " ".join(ok.inner_text().split()).endswith(f"Delete “{name}”")
        assert ok.evaluate(
            "(b) => [b.textContent.split('Delete').length, b.querySelectorAll('svg').length]"
        ) == [2, 1]
        page.keyboard.press("Escape")
        page.locator(".mtgbox-scrim").wait_for(state="detached")


def test_the_count_on_the_template_button_follows_the_ticks(go) -> None:
    page = go("/decks/50/settings")
    page.locator("[data-box-open='tplbox']").click()
    box = page.locator("#tplbox")
    ticks = box.locator("input[name=template]")
    ticks.first.wait_for(state="visible")
    ok = box.locator(".acts button[type=submit]")
    assert ticks.count() == 2 and ok.locator("svg").count() == 1
    for tick, words in ((0, "Add 1 category"), (1, "Add 2 categories"), (0, "Add 1 category")):
        ticks.nth(tick).click()
        redrawn(page)
        assert " ".join(ok.inner_text().split()) == words
        assert ok.locator("svg").count() == 1


def _reachable(page, mode: str | None) -> None:
    page.evaluate(
        "() => document.querySelectorAll('.cardview, .cardview *').forEach((e) => { e.scrollTop = 99999; })"
    )
    redrawn(page)
    acts = page.locator(".cardview.open .acts, .cardview:not([hidden]) .acts").first
    box = acts.evaluate(RECT)
    assert acts.evaluate("(e) => e.scrollHeight - e.clientHeight") <= 1
    ctl = 88 if mode == "browser" else 44
    buttons = acts.locator("> .btn:visible").all()
    assert len(buttons) > 2
    for b in buttons:
        r = b.evaluate(RECT)
        assert _inside(r, box), (b.inner_text(), r, box)
        lines = len({round(q[1]) for q in b.evaluate(LINES)})
        assert r[3] - r[1] <= max(ctl, 48 * lines + 24), (b.inner_text(), r)


@pytest.mark.parametrize("side", [False, True])
@pytest.mark.parametrize("mode", SCALES)
def test_every_button_of_the_viewer_can_be_reached_after_a_failed_add(
    go, mode: str | None, side: bool
) -> None:
    page = go("/decks/42")
    page.route(
        "**/collection/api/add",
        lambda r: r.fulfill(status=500, content_type="application/json", body='{"error": "x"}'),
    )
    _scale(page, mode)
    page.evaluate(
        "(side) => document.querySelector(side ? '.deckview li.row.side' : '.deckview li.row').click()", side
    )
    page.locator(".cardview .acts").wait_for()
    page.locator(".cardview .acts button", has_text="Add to binder").evaluate("(b) => b.click()")
    page.locator(".cardview .notice.error[role=alert]").wait_for()
    quiet(page)
    _reachable(page, mode)


@pytest.mark.parametrize("mode", SCALES)
def test_every_button_of_the_goldfish_viewer_can_be_reached(go, mode: str | None) -> None:
    page = go("/decks/42/goldfish")
    page.locator("main button:visible", has_text="Keep").first.click()
    _scale(page, mode)
    page.evaluate(
        """() => document.querySelector('#gf-hand [data-id], .gf-hand .c, [data-zone=hand] .c, .gf-zone .c')
          .click()"""
    )
    page.locator(".cardview .acts .btn").first.wait_for()
    quiet(page)
    _reachable(page, mode)


@pytest.mark.parametrize("mode", SCALES)
def test_the_answer_in_the_add_sheet_is_not_squeezed_under_its_buttons(go, mode: str | None) -> None:
    page = go("/cards?q=s")
    page.evaluate("() => document.querySelector('button.add').click()")
    page.locator(".addsheet .mtgbox").wait_for()
    page.evaluate(
        """(t) => { const m = document.querySelector('.addsheet .msg');
          m.className = 'msg err'; m.hidden = false; m.textContent = t; }""",
        LONG_ERROR,
    )
    _scale(page, mode)
    page.evaluate("() => { const b = document.querySelector('.addsheet .body'); b.scrollTop = 99999; }")
    msg = page.locator(".addsheet .msg")
    top = page.locator(".addsheet .acts").evaluate(RECT)[1]
    assert max(q[3] for q in msg.evaluate(LINES)) <= top
    assert page.evaluate(CUT, ".addsheet .msg") == []


@pytest.mark.parametrize("mode", SCALES)
def test_a_long_name_in_a_menu_or_picker_keeps_all_its_words(go, mode: str | None) -> None:
    page = go("/cards?q=s")
    page.evaluate("() => document.querySelector('button.add').click()")
    page.locator(".addsheet .msel-btn").first.wait_for()
    _scale(page, mode)
    page.evaluate("() => document.querySelector('.addsheet .msel-btn').click()")
    page.locator(".msel-list [role=option]").first.wait_for()
    page.evaluate(
        """(w) => { document.querySelector('.msel-list [role=option]').textContent =
          w + ' ' + w + ' and more words'; }""",
        LONG_WORD,
    )
    _scale(page, None)
    assert page.evaluate(CUT, ".msel-list [role=option]") == []
    wide = page.evaluate(
        "() => { const l = document.querySelector('.msel-list'); return l.scrollWidth - l.clientWidth; }"
    )
    assert wide <= 1


@pytest.mark.parametrize("group", ["", "grp", "sub", "finsub"])
def test_a_long_menu_never_squeezes_its_rows(go, group: str) -> None:
    page = go("/decks/42")
    _scale(page, "text")
    page.evaluate("() => document.querySelector('.deckview .kebab, .kebab').click()")
    page.locator(".ctxmenu").wait_for()
    page.evaluate(
        """([group, w]) => {
          const menu = document.querySelector('.ctxmenu');
          let into = menu;
          if (group) {
            into = document.createElement('div');
            into.className = group;
            into.style.cssText = 'display:flex;flex-direction:column;max-height:300px';
            menu.appendChild(into);
          }
          for (let i = 0; i < 24; i++) {
            const b = document.createElement('button');
            b.className = 'long';
            b.setAttribute('role', 'menuitem');
            b.textContent = 'Move to ' + w + ' number ' + i;
            into.appendChild(b);
          }
        }""",
        [group, LONG_WORD],
    )
    redrawn(page)
    assert page.locator(".ctxmenu .long:visible").count() == 24
    assert page.evaluate(CUT, ".ctxmenu .long") == []


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_a_scrolled_menu_stays_on_solid_ground(go, theme: str) -> None:
    page = go("/decks/42", 673, 420)
    page.evaluate("(t) => document.documentElement.setAttribute('data-theme', t)", theme)
    page.evaluate(
        """() => { const e = document.querySelector('.deckview .kebab');
          e.scrollIntoView({ block: 'center' }); e.click(); }"""
    )
    menu = page.locator(".ctxmenu")
    menu.wait_for()
    for top in (0, 30, 99999):
        menu.evaluate("(m, y) => { m.scrollTop = y; }", top)
        redrawn(page)
        look = menu.evaluate(
            """(m) => { const c = getComputedStyle(m);
              return [m.scrollHeight > m.clientHeight, c.maskImage, c.webkitMaskImage, c.opacity,
                c.backgroundColor]; }"""
        )
        assert look[0] and look[1] == "none" and look[2] == "none" and look[3] == "1", look
        assert "rgba" not in look[4], look
        cues = menu.evaluate(
            "(m) => ['::before', '::after'].map((p) => getComputedStyle(m, p).content !== 'none')"
        )
        assert cues == [top > 0, top < 99999], (top, cues)


def test_the_card_viewer_never_shows_the_page_through_its_edge_for_a_moment(go) -> None:
    page = go("/decks/42", 600, 1800)
    page.evaluate("() => document.querySelector('.deckview li.row').click()")
    page.locator(".cardview .acts").wait_for()
    quiet(page)
    seen = page.evaluate(
        """() => new Promise((done) => {
          const view = document.querySelector('.cardview'), box = view.querySelector('.box');
          const look = () => [getComputedStyle(box).maskImage !== 'none',
            getComputedStyle(view, '::before').display !== 'none'];
          const before = look();
          box.addEventListener('scroll', () => done([before, look()]), { once: true });
          const more = document.createElement('div');
          more.style.cssText = 'height:2000px;flex:none';
          box.appendChild(more);
          box.style.overflow = 'auto';
          box.scrollTop = 60;
        })"""
    )
    assert seen == [[False, False], [True, True]]


TITLES = [
    f"Move the folder “{LONG_WORD}”",
    LONG_WORD,
    "Compare “Aesi, Tyrant of Gyre Strait: Lands Matter Big Ramp Value Pile (Budget Upgrade, v3)”",
    "Export",
]


@pytest.mark.parametrize("width", [360, 412, 673, 1280])
def test_the_title_of_a_box_runs_clear_of_its_close_cross(go, width: int) -> None:
    page = go("/lists", width)
    for mode in SCALES:
        for title in TITLES:
            page.evaluate(
                """(t) => { const p = document.createElement('p'); p.textContent = 'Words';
                  window.MtgBox.open({ title: t, body: p }); }""",
                title,
            )
            quiet(page)
            _scale(page, mode)
            cross = page.locator(".mtgbox .bx").first.evaluate(RECT)
            radius = (cross[3] - cross[1]) / 2
            mid = ((cross[0] + cross[2]) / 2, (cross[1] + cross[3]) / 2)
            for q in page.locator(".mtgbox .bh h2").evaluate(LINES):
                trim = (q[3] - q[1]) * 0.18
                near = min(max(mid[1], q[1] + trim), q[3] - trim)
                away = max(q[0] - mid[0], mid[0] - q[2], 0)
                apart = (away**2 + (near - mid[1]) ** 2) ** 0.5
                assert apart >= radius - 1, (mode, title, q, cross, apart)
            page.evaluate("() => window.MtgBox.close()")
            page.locator(".mtgbox-scrim").wait_for(state="detached")
            page.evaluate("() => window.__pp.setScale('text', 1)")
            page.evaluate("() => window.__pp.setScale('browser', 1)")


PICK = """() => window.MtgPrintPick.open({ name: 'Aesi, Tyrant of Gyre Strait',
  current: { set: 'cmr', number: '365' }, onPick: () => {} })"""


@pytest.mark.parametrize("width", [360, 673, 1280])
@pytest.mark.parametrize("mode", SCALES)
def test_the_search_icon_of_the_printing_picker_stands_clear_of_the_words(
    go, width: int, mode: str | None
) -> None:
    page = go("/decks/42", width, 1000)
    page.evaluate(PICK)
    page.locator(".pptile").first.wait_for()
    quiet(page)
    _scale(page, mode)
    icon = page.locator(".ppq svg").first.evaluate(RECT)
    room = page.locator("#pp-q").evaluate(
        "(e) => e.getBoundingClientRect().left + parseFloat(getComputedStyle(e).paddingLeft)"
    )
    assert icon[2] <= room, (icon, room)


@pytest.mark.parametrize("width", [360, 673, 1280])
@pytest.mark.parametrize("mode", SCALES)
def test_the_mark_of_the_chosen_printing_stands_clear_of_the_name(go, width: int, mode: str | None) -> None:
    page = go("/decks/42", width, 1000)
    page.evaluate(PICK)
    page.locator(".pptile").first.wait_for()
    quiet(page)
    _scale(page, mode)
    page.evaluate(
        """() => { const t = document.querySelector('.pptile:has(.ppmark)');
          const i = t.querySelector('.ppimg img');
          if (i) i.dispatchEvent(new Event('error')); }"""
    )
    redrawn(page)
    words = page.locator(".pptile:has(.ppmark) .ph")
    assert words.count() == 1
    mark = page.locator(".ppmark").first.evaluate(RECT)
    first = min(q[1] + (q[3] - q[1]) * 0.12 for q in words.evaluate(LINES))
    assert first >= mark[3], (mark, words.evaluate(LINES))


@pytest.mark.parametrize("mode", SCALES)
def test_the_color_tag_form_of_a_selection_fits_the_page(go, mode: str | None) -> None:
    page = go("/decks/42")
    page.evaluate("() => document.querySelector('.pickstart').click()")
    page.evaluate("() => document.querySelector('.deckview .c, .deckview .row').click()")
    page.evaluate(
        """() => [...document.querySelectorAll('.bulkbar button')]
          .find((b) => /Color tag/.test(b.textContent)).click()"""
    )
    page.locator(".bulkbar .tagform").wait_for()
    _scale(page, mode)
    assert page.evaluate("() => document.documentElement.scrollWidth - innerWidth") <= 0
    bar = page.locator(".bulkbar").evaluate(RECT)
    for e in page.locator(".bulkbar .tagform > *:visible").all():
        r = e.evaluate(RECT)
        assert r[0] >= bar[0] - 1 and r[2] <= bar[2] + 1, (e.inner_text(), r, bar)


@pytest.mark.parametrize("width", [360, 412])
def test_nothing_on_the_page_is_drawn_over_the_card_suggestions(go, width: int) -> None:
    page = go("/decks/42?view=stacks", width)
    trail = page.locator(".deckview .stackhead .kebab.ww-trail")
    for size in range(20, 47, 2):
        page.evaluate(
            """(word) => {
              const head = document.querySelector('.deckview .stackhead h2, .deckview .stackhead');
              window.__name = window.__name || (() => {
                const walk = document.createTreeWalker(head, NodeFilter.SHOW_TEXT);
                let t;
                while ((t = walk.nextNode()))
                  if (t.nodeValue.trim().length > 3 && !t.parentElement.closest('button')) return t;
              })();
              window.__name.nodeValue = word;
            }""",
            LONG_WORD[:size],
        )
        resize(page, {"width": width + 1, "height": 800})
        redrawn(page)
        resize(page, {"width": width, "height": 800})
        settled(page)
        redrawn(page)
        if trail.count():
            break
    assert trail.count()
    page.evaluate(
        """() => window.scrollTo(0,
          document.querySelector('#quick').getBoundingClientRect().top + scrollY - 120)"""
    )
    page.locator("#quick").click()
    page.keyboard.type("so")
    page.locator("#quick-list li").first.wait_for()
    quiet(page)
    over_it = page.evaluate(
        """() => {
          const l = document.querySelector('#quick-list'), q = l.getBoundingClientRect();
          const hits = new Set();
          for (let y = q.top + 12; y < Math.min(q.bottom - 12, innerHeight - 90); y += 4)
            for (let x = q.left + 12; x < q.right - 12; x += 4) {
              const e = document.elementFromPoint(x, y);
              if (e && !l.contains(e)) hits.add((e.closest('button, a') || e).className);
            }
          return [...hits].map(String);
        }"""
    )
    assert over_it == []


def test_the_site_check_measures_the_real_room_for_a_hint(go) -> None:
    page = go("/lists")
    page.evaluate(
        """() => { document.querySelector('main').innerHTML =
          '<input type=search placeholder="Filter by set" '
          + 'style="box-sizing:border-box;border:1px solid;">'; }"""
    )
    field = page.locator("main input")
    need = field.evaluate(
        """(e) => { const c = getComputedStyle(e), d = document.createElement('canvas').getContext('2d');
          d.font = `${c.fontStyle} ${c.fontWeight} ${c.fontSize} ${c.fontFamily}`;
          return d.measureText(e.placeholder).width; }"""
    )
    opts = {
        "touch": True,
        "app": False,
        "boxSel": site.BOXES,
        "hostile": site.HOSTILE,
        "allowCut": site.ALLOW_CUT,
        "allowLong": site.ALLOW_LONG,
        "allowHide": site.ALLOW_HIDE,
        "allowFull": site.ALLOW_FULL,
        "allowOver": site.ALLOW_OVER,
        "zooms": ["none"],
        "layers": [],
        "rootNone": False,
        "state": "test",
        "layerSeen": [],
        "profile": False,
    }
    for spare, cut in ((3, False), (-3, True)):
        field.evaluate(
            """(e, w) => { e.style.cssText += `;width:${w + 62}px !important;min-width:0 !important;
              max-width:none !important;padding:0 10px 0 50px !important`; }""",
            need + spare,
        )
        found = page.evaluate(site.CHECKS, [opts])
        assert any("the hint" in f for f in found) is cut, (spare, found)


SHUT = """(sel) => { const x = document.querySelector(sel), r = x.getBoundingClientRect();
  let p = x.parentElement;
  while (p && !(/(auto|scroll)/.test(getComputedStyle(p).overflowY) && p.scrollHeight > p.clientHeight + 1))
    p = p.parentElement;
  const marks = [[.5, .5], [.1, .1], [.9, .1], [.1, .9], [.9, .9]].map(([a, b]) => {
    const e = document.elementFromPoint(r.left + r.width * a, r.top + r.height * b);
    return !!e && (x.contains(e) || !!e.closest('.bxhold, .hold, .xhold')); });
  return { at: [r.left, r.top], tall: !!p, top: p ? p.scrollTop : 0, marks,
    beside: p ? !!document.elementFromPoint(p.getBoundingClientRect().left + 24, r.top + r.height / 2)
      ?.closest('.bxhold, .hold, .xhold') : false }; }"""
ROLL = """([sel, by]) => { let p = document.querySelector(sel).parentElement;
  while (p && !(/(auto|scroll)/.test(getComputedStyle(p).overflowY) && p.scrollHeight > p.clientHeight + 1))
    p = p.parentElement;
  if (p) p.scrollTop = by; }"""


def _stays(page, sel: str) -> None:
    first = page.evaluate(SHUT, sel)
    assert first["tall"] and first["marks"][0], first
    for by in (90, 333, 99999):
        page.evaluate(ROLL, [sel, by])
        redrawn(page)
        quiet(page)
        now = page.evaluate(SHUT, sel)
        assert now["top"] > 0, now
        assert now["at"] == pytest.approx(first["at"], abs=1), (by, first, now)
        assert all(now["marks"]), (by, now)
        assert now["beside"], (by, now)


@pytest.mark.parametrize(
    "width,height,mode",
    [(360, 800, "text"), (412, 915, "browser"), (673, 560, "text"), (844, 390, None)],
)
def test_the_close_cross_of_a_tall_box_stays_in_view(go, width: int, height: int, mode: str | None) -> None:
    page = go("/lists", width, height)
    _scale(page, mode)
    page.evaluate(
        """() => { const d = document.createElement('div');
          for (let i = 0; i < 30; i++) { const l = document.createElement('label');
            l.append('A line of words that fills the box from side to side ' + i,
              document.createElement('input'));
            d.append(l); }
          const b = window.MtgBox.button;
          window.MtgBox.open({ title: 'Compare Aesi with the deck saved on Monday', body: d,
            actions: [b('Cancel', 'btn'), b('Save changes', 'primary')] }); }"""
    )
    quiet(page)
    whole = (width, height) == (673, 560)
    assert page.locator(".mtgbox.flow").count() == int(whole)
    if whole:
        _stays(page, ".mtgbox .bx")
    else:
        first = page.evaluate(SHUT, ".mtgbox .bx")
        for by in (90, 333, 99999):
            page.locator(".mtgbox .body").evaluate("(b, by) => { b.scrollTop = by; }", by)
            redrawn(page)
            now = page.evaluate(SHUT, ".mtgbox .bx")
            assert now["at"] == first["at"] and now["marks"][0], (by, first, now)
            assert page.locator(".mtgbox .body").evaluate("(b) => b.scrollTop") > 0
    page.locator(".mtgbox input").last.focus()
    for _ in range(12):
        page.keyboard.press("Shift+Tab")
    quiet(page)
    cross = page.locator(".mtgbox .bx").evaluate(RECT)
    field = page.locator(".mtgbox input:focus").evaluate(RECT)
    assert field[1] >= cross[3] - 1 or field[2] <= cross[0] + 1, (field, cross)
    page.locator(".mtgbox .bx").click()
    page.locator(".mtgbox-scrim").wait_for(state="detached")


@pytest.mark.parametrize(
    "width,height,mode",
    [(360, 700, None), (412, 800, "text"), (520, 600, None), (673, 800, None), (844, 390, "browser")],
)
def test_the_close_cross_of_the_card_viewer_stays_in_view(
    go, width: int, height: int, mode: str | None
) -> None:
    page = go("/decks/42?view=text", width, height)
    _scale(page, mode)
    page.evaluate("() => document.querySelector('.deckview li.row').click()")
    page.locator(".cardview .acts").wait_for()
    quiet(page)
    page.locator(".cardview .more > button").first.click()
    page.locator(".cardview .rulings p").first.wait_for()
    quiet(page)
    page.evaluate(ROLL, [".cardview .close", 0])
    quiet(page)
    _stays(page, ".cardview .close")
    page.locator(".cardview .close").click()
    page.locator(".cardview.open").wait_for(state="detached")


def test_a_field_reached_by_the_keyboard_stands_clear_of_the_close_cross(go) -> None:
    page = go("/decks/42", 412, 915)
    _scale(page, "text")
    page.evaluate("() => { window.MtgBox.openElement('help'); }")
    quiet(page)
    page.locator("#help .acts button").last.focus()
    for _ in range(12):
        page.keyboard.press("Shift+Tab")
        redrawn(page)
        quiet(page)
        if page.evaluate("() => document.activeElement.name") == "goals":
            break
    field = page.locator("#help [name=goals]").evaluate(RECT)
    rolled = "() => Math.max(...['#help', '#help .body'].map((q) => document.querySelector(q).scrollTop))"
    assert page.evaluate(rolled) > 0
    assert field[1] >= page.locator("#help .bx").evaluate(RECT)[3], field


CROSS = ":is(.close, .bx)"
SHEETS = {
    "edhplay": ("/decks/42", "() => document.querySelector('[data-edhplay]').click()", ".edhplay-dialog"),
    "printings": ("/decks/42", PICK, ".printpick"),
    "add": ("/cards?q=sol", "() => document.querySelector('button[data-add]').click()", ".addsheet"),
}


@pytest.mark.parametrize("which", list(SHEETS))
def test_the_close_cross_of_a_tall_sheet_stays_in_view(go, which: str) -> None:
    path, opening, root = SHEETS[which]
    page = go(path, 360, 420 if which == "add" else 780)
    _scale(page, "text")
    page.evaluate(opening)
    page.locator(f"{root} {CROSS}").wait_for()
    quiet(page)
    page.evaluate(ROLL, [f"{root} {CROSS}", 0])
    redrawn(page)
    first = page.evaluate(SHUT, f"{root} {CROSS}")
    title = page.locator(f"{root} :is(h2, h3)").first.evaluate(LINES)
    cross = page.locator(f"{root} {CROSS}").evaluate(RECT)
    assert (first["tall"] or which == "edhplay") and first["marks"][0], first
    assert title and all(q[2] <= cross[0] or q[1] >= cross[3] - 1 for q in title), (cross, title)
    if which == "edhplay":
        for by in (90, 99999):
            words = page.locator(f"{root} .body")
            assert words.evaluate("(e, by) => { e.scrollTop = by; return e.scrollTop; }", by) > 0
            redrawn(page)
            now = page.evaluate(SHUT, f"{root} {CROSS}")
            assert now["at"] == pytest.approx(first["at"], abs=1) and now["marks"][0], now
            low = page.locator(f"{root} .acts .btn-primary").bounding_box()
            assert low and low["y"] > 0 and low["y"] + low["height"] <= 780, low
        page.locator(f"{root} {CROSS}").click()
        page.locator(f"{root} {CROSS}").wait_for(state="hidden")
        return
    for by in (90, 99999):
        page.evaluate(ROLL, [f"{root} {CROSS}", by])
        redrawn(page)
        now = page.evaluate(SHUT, f"{root} {CROSS}")
        assert now["top"] > 0 and now["at"] == pytest.approx(first["at"], abs=1) and all(now["marks"]), now
    page.locator(f"{root} {CROSS}").click()
    page.locator(f"{root} {CROSS}").wait_for(state="hidden")


NOTED = """() => {
  const row = document.querySelector(".deckview .row[data-card='Cultivate']");
  row.setAttribute('data-notes', '1'); row.scrollIntoView({ block: 'center' });
}"""
REFUSED = {
    "ok": True,
    "applied": False,
    "needs_confirm": True,
    "why": "This card is not legal in the format.",
    "proposal_id": "p1",
}


def _menu_of(page, name: str):
    page.locator(f".deckview .row[data-card='{name}']").first.click(button="right")
    menu = page.locator(".ctxmenu[role=menu]")
    menu.wait_for()
    return menu


@pytest.mark.parametrize("width", [360, 1280])
def test_a_question_closes_the_card_menu_it_was_asked_from(go, width: int) -> None:
    page = go("/decks/42?view=text", width, 800)
    page.evaluate(NOTED)
    _menu_of(page, "Cultivate").locator("[role=menuitem]", has_text="Remove from deck").click()
    box = page.locator(".mtgbox-scrim .mtgbox")
    box.wait_for()
    assert page.locator(".ctxmenu").count() == 0
    box.locator("button", has_text="Keep it").click()
    box.wait_for(state="detached")
    quiet(page)
    assert page.evaluate("() => document.activeElement.getAttribute('data-card')") == "Cultivate"
    assert page.locator(".ctxmenu, .cs-scrim").count() == 0


def test_a_question_after_a_step_in_the_card_menu_closes_the_menu(go) -> None:
    page = go("/decks/42?view=text", 1280, 800)
    page.route("**/api/v1/decks/42/edit", lambda r: r.fulfill(status=200, json=REFUSED))
    page.route("**/api/v1/proposals/*/reject", lambda r: r.fulfill(status=200, json={"ok": True}))
    _menu_of(page, "Cultivate").locator(".step").last.click()
    box = page.locator(".mtgbox-scrim .mtgbox", has_text="Save anyway?")
    box.wait_for()
    assert page.locator(".ctxmenu").count() == 0
    box.locator("button", has_text="Don't save").click()
    box.wait_for(state="detached")


@pytest.mark.parametrize("mode", [None, "text"])
@pytest.mark.parametrize("width", [360, 412, 1280])
def test_a_message_is_drawn_over_the_open_card_viewer(go, width: int, mode: str | None) -> None:
    page = go("/decks/42?view=text", width, 800)
    _scale(page, mode)
    held = []
    page.route("**/api/v1/decks/42/edit", lambda r: held.append(r))
    page.evaluate("() => document.querySelector('.deckview li.row').click()")
    page.locator(".cardview .acts").wait_for()
    quiet(page)
    page.locator(".cardview .qtyctl button").last.click()
    note = page.locator(".deck-toast", has_text="Saving")
    note.wait_for()
    quiet(page)
    assert page.locator(".cardview.open").count() == 1
    seen = note.locator(".msg").evaluate(
        "(e) => { const r = e.getBoundingClientRect(); return [[2, 2], [r.width / 2, r.height / 2],"
        " [r.width - 2, r.height - 2]].map(([x, y]) => !!document.elementFromPoint(r.left + x, r.top + y)"
        ".closest('.deck-toast')); }"
    )
    assert seen == [True, True, True]
    for r in held:
        r.abort()


@pytest.mark.parametrize("mode", [None, "browser", "text"])
def test_the_color_tag_form_keeps_the_page_as_wide_as_the_screen(go, mode: str | None) -> None:
    page = go("/decks/42?view=table", 360, 800)
    _scale(page, mode)
    page.evaluate("() => window.MtgDeckTag(document.querySelector('.deckview [data-card]'))")
    page.locator(".bulkbar .tagform").wait_for()
    quiet(page)
    assert page.evaluate("() => document.documentElement.scrollWidth - innerWidth") <= 0


VIEWER_PAGES = [
    "/decks/42",
    "/decks/42/compare?with=50",
    "/decks/42/goldfish",
    "/cards?q=sol",
    "/collection",
    "/binder",
    "/watchlist",
    "/history/reports/r1",
]


@pytest.mark.parametrize("path", VIEWER_PAGES)
def test_every_page_with_the_card_viewer_draws_it_as_a_pop_up(go, path: str) -> None:
    page = go(path, 412, 915)
    page.evaluate("() => window.MtgCardView.open({ name: 'Sol Ring', type: 'Artifact' }, [])")
    quiet(page)
    got = page.locator(".cardview").evaluate(
        "(e) => [getComputedStyle(e).position, getComputedStyle(e.querySelector('.box')).display]"
    )
    assert got == ["fixed", "grid"]


FLIPS = """(two) => {
  const svg = '<svg xmlns="http://www.w3.org/2000/svg" width="50" height="70"/>';
  const pic = 'data:image/svg+xml,' + encodeURIComponent(svg);
  const card = { name: 'Delver', type: 'Creature', img: pic };
  if (two) card.back = pic;
  window.MtgCardView.open(card, []);
}"""


@pytest.mark.parametrize("two", [False, True])
@pytest.mark.parametrize(
    ("width", "height"),
    [(740, 360), (844, 390), (915, 412), (720, 480), (911, 512), (1366, 560), (1366, 768)],
)
def test_the_viewers_picture_stands_whole_in_a_low_window(go, width: int, height: int, two: bool) -> None:
    page = go("/decks/42?view=text", width, height)
    page.evaluate(FLIPS, two)
    page.locator(".cardview.open .pane").wait_for()
    quiet(page)
    assert page.locator(".cardview .flip").is_visible() == two
    end = page.locator(".cardview .box").evaluate(
        "(e) => e.getBoundingClientRect().bottom - parseFloat(getComputedStyle(e).paddingBottom)"
    )
    foot = page.locator(".cardview .pane").evaluate(
        "(e) => Math.max(...[...e.children].filter((c) => c.getClientRects().length)"
        ".map((c) => c.getBoundingClientRect().bottom))"
    )
    assert foot <= end + 1, (foot, end)


@pytest.mark.parametrize(("two", "least"), [(False, 170), (True, 100)])
def test_the_viewers_picture_keeps_its_size_where_the_viewer_scrolls(go, two: bool, least: int) -> None:
    page = go("/decks/42?view=text", 915, 412)
    _scale(page, "text")
    page.evaluate(FLIPS, two)
    page.locator(".cardview.open .pane").wait_for()
    quiet(page)
    box = page.locator(".cardview .box")
    assert box.evaluate("(e) => e.scrollHeight > e.clientHeight && getComputedStyle(e).overflowY") == "auto"
    wide = page.locator(".cardview .pane").evaluate(
        "(e) => Math.max(...[...e.querySelectorAll(':scope > :is(img, .ph)')]"
        ".map((c) => c.getBoundingClientRect().width))"
    )
    assert wide >= least, wide


@pytest.mark.parametrize("mode", [None, "text"])
def test_more_in_the_card_menu_lines_up_with_the_other_rows(go, mode: str | None) -> None:
    page = go("/decks/42?view=text", 360, 800)
    _scale(page, mode)
    _menu_of(page, "Cultivate")
    quiet(page)
    rows = page.evaluate("""() => [...document.querySelectorAll('.ctxmenu button')]
      .filter((b) => /Pin card|^More/.test(b.textContent)).map((b) => {
        const i = b.querySelector('svg').getBoundingClientRect(), r = document.createRange();
        r.selectNodeContents([...b.childNodes].find((n) => n.nodeType === 3 && n.textContent.trim()));
        return [i.left, i.width, r.getBoundingClientRect().left]; })""")
    assert len(rows) == 2 and all(abs(a - b) <= 0.5 for a, b in zip(*rows, strict=True)), rows


@pytest.mark.parametrize("mode", [None, "text", "browser"])
@pytest.mark.parametrize("width", [320, 360, 412, 600, 673, 834, 1280])
def test_the_custom_card_box_holds_its_rows(go, width: int, mode: str | None) -> None:
    page = go("/lists/custom", width, 1000)
    _scale(page, mode)
    page.evaluate("() => document.querySelector('.lp .tr[data-row] .kebab').click()")
    page.locator(".ctxmenu [role=menuitem]", has_text="Edit…").click()
    page.locator(".mtgbox-scrim .mtgbox .lp-img").first.wait_for()
    quiet(page)
    page.evaluate("""() => { const c = document.querySelector('.mtgbox .lp-crop'), 
      i = document.createElement("img");
      i.className = 'lp-cur'; i.src = '/static/none.png'; c.replaceChildren('Picture set', i); }""")
    page.locator(".mtgbox .lp-crop .lp-why").wait_for()
    quiet(page)
    got = page.locator(".mtgbox-scrim .mtgbox .body").evaluate("""(b) => {
      const c = b.querySelector('.lp-crop');
      return { over: b.scrollWidth - b.clientWidth, words: c.scrollHeight - c.clientHeight,
        wide: c.scrollWidth - c.clientWidth, crop: c.offsetWidth,
        artist: b.querySelector('#f-a').offsetWidth, room: b.clientWidth,
        em: parseFloat(getComputedStyle(document.documentElement).fontSize) }; }""")
    assert got["over"] <= 1 and got["words"] <= 1 and got["wide"] <= 1, got
    assert got["artist"] >= min(10 * got["em"], got["room"] * 0.8), got


@pytest.mark.parametrize("width", [412, 600, 1280])
def test_the_fields_keep_their_width_while_a_picture_is_cropped(go, width: int) -> None:
    from io import BytesIO

    from PIL import Image

    file = BytesIO()
    Image.new("RGB", (500, 700), "teal").save(file, "PNG")
    page = go("/lists/custom", width, 1000)
    page.evaluate("() => document.querySelector('.lp .tr[data-row] .kebab').click()")
    page.locator(".ctxmenu [role=menuitem]", has_text="Edit…").click()
    with page.expect_file_chooser() as chosen:
        page.locator(".mtgbox .lp-face:not([hidden]) .lp-pick").first.click()
    chosen.value.set_files({"name": "a.png", "mimeType": "image/png", "buffer": file.getvalue()})
    page.locator(".mtgbox .lp-cropper:not([hidden])").wait_for()
    quiet(page)
    got = page.locator(".mtgbox-scrim .mtgbox .body").evaluate(
        "(b) => ({ over: b.scrollWidth - b.clientWidth, room: b.clientWidth,"
        " artist: b.querySelector('#f-a').offsetWidth, crop: b.querySelector('.lp-crop').offsetWidth,"
        " picture: b.querySelector('.lp-crop img').offsetWidth })"
    )
    assert got["over"] <= 1 and got["artist"] >= got["room"] * 0.9 and got["crop"] >= 160, got
    assert got["picture"] >= got["crop"] - 4, got


@pytest.mark.parametrize("mode", [None, "browser", "text"])
@pytest.mark.parametrize("width", [320, 412, 600, 1280])
def test_the_picture_frame_of_a_custom_card_keeps_its_size(go, width: int, mode: str | None) -> None:
    page = go("/lists/custom", width, 1000)
    _scale(page, mode)
    page.evaluate("() => document.querySelector('.lp .tr[data-row] .kebab').click()")
    page.locator(".ctxmenu [role=menuitem]", has_text="Edit…").click()
    frame = page.locator(".mtgbox-scrim .lp-crop").first
    frame.wait_for()
    for words in ("No picture yet", "Picture set"):
        frame.evaluate("(e, t) => { e.textContent = t; }", words)
        quiet(page)
        got = frame.evaluate(
            "(e) => { const r = e.getBoundingClientRect();"
            " return [r.width, r.height, e.scrollWidth - e.clientWidth, e.scrollHeight - e.clientHeight]; }"
        )
        assert abs(got[0] - 168) <= 1 and abs(got[1] - 235.2) <= 1 and got[2] <= 1 and got[3] <= 1, got
    for name in (
        "Grizzled Mentor",
        "Asmoranomardicadaistinaculdacar",
        "The Long Name of a Custom Card, Keeper of Words",
    ):
        frame.evaluate(
            """(e, name) => { document.querySelector('.mtgbox #f-n').value = name;
              const i = document.createElement('img'); i.className = 'lp-cur'; i.src = '/static/none.png';
              e.replaceChildren('Picture set', i); }""",
            name,
        )
        frame.locator(".lp-nm", has_text=name).wait_for()
        quiet(page)
        got = frame.evaluate("""(e) => { const r = e.getBoundingClientRect(), broken = [];
          const all = document.createTreeWalker(e, NodeFilter.SHOW_TEXT);
          for (let t; (t = all.nextNode());) for (const m of t.data.matchAll(/[^\\s-]+/g)) {
            const q = document.createRange(); q.setStart(t, m.index); q.setEnd(t, m.index + m[0].length);
            if (new Set([...q.getClientRects()].map((b) => Math.round(b.top))).size > 1) broken.push(m[0]);
          }
          return { w: r.width, h: r.height, broken, wide: e.scrollWidth - e.clientWidth,
            cut: e.scrollHeight - e.clientHeight, size: parseFloat(getComputedStyle(e).fontSize) }; }""")
        assert abs(got["w"] - 168) <= 1 and abs(got["h"] - 235.2) <= 1, got
        assert not got["broken"] and got["wide"] <= 1 and got["cut"] <= 1 and got["size"] >= 8, got
    frame.evaluate(sized("(e) => { document.documentElement.style.fontSize = '28px'; }"))
    quiet(page)
    got = frame.evaluate("(e) => [e.offsetWidth, e.offsetHeight, e.scrollHeight - e.clientHeight]")
    assert abs(got[0] - 168) <= 1 and abs(got[1] - 235) <= 1 and got[2] <= 1, got


SAY = """(text) => { const b = document.createElement('button'); b.type = 'button'; b.className = 'btn';
  b.textContent = 'Try again'; window.MtgMenu.toast(text, { error: true, actions: [b] }); }"""
COVERED = """(sel) => {
  const note = document.querySelector('.toast');
  const over = [...document.querySelectorAll(sel)].filter((e) => e.getClientRects().length).pop();
  const at = (x, y) => document.elementFromPoint(x, y);
  const shown = (c, x, y) => {
    if (x < 0 || y < 0 || x > innerWidth || y > innerHeight) return false;
    for (let e = c.parentElement; e; e = e.parentElement) {
      const q = e.getBoundingClientRect();
      if (getComputedStyle(e).overflowY !== 'visible'
        && (y < q.top || y > q.bottom || x < q.left || x > q.right)) return false;
      if (e === over) return true;
    }
    return true;
  };
  const out = [];
  const look = (when) => {
    for (const c of over.querySelectorAll('a[href],button,input,select,textarea,[role=menuitem]')) {
      if (!c.getClientRects().length) continue;
      const r = c.getBoundingClientRect();
      for (const fx of [.05, .5, .95]) for (const fy of [.1, .5, .9]) {
        const x = r.left + r.width * fx, y = r.top + r.height * fy;
        const hit = shown(c, x, y) && at(x, y);
        if (hit && hit.closest('.toast')) out.push(when + ': ' + (c.textContent.trim() || c.id || c.tagName));
      }
    }
  };
  look('at first');
  const moves = [over, ...over.querySelectorAll('*')].filter((e) => e.scrollHeight > e.clientHeight + 1
    && /auto|scroll/.test(getComputedStyle(e).overflowY));
  moves.forEach((e) => { e.scrollTop = e.scrollHeight; });
  look('at the end');
  moves.forEach((e) => { e.scrollTop = 0; });
  for (const c of note.querySelectorAll('button,.msg')) {
    c.scrollIntoView({ block: 'center' });
    const r = c.getBoundingClientRect(), hit = at(r.left + r.width / 2, r.top + r.height / 2);
    if (!hit || !hit.closest('.toast')) out.push('of the message: ' + c.textContent);
  }
  return [...new Set(out)];
}"""


def _over(page, what: str) -> str:
    if what in ("card menu", "printing picker"):
        menu = _menu_of(page, "Cultivate")
        if what == "card menu":
            return ".ctxmenu"
        menu.locator("[role=menuitem]", has_text="Printings…").evaluate("(e) => e.click()")
        page.locator(".printpick.open .ppbox").wait_for()
        page.locator(".printpick.open .pptile").first.wait_for()
        return ".printpick.open"
    if what == "deck menu":
        page.locator(".btn.deckmenu").first.click()
        page.locator(".ctxmenu").wait_for()
        return ".ctxmenu"
    if what == "card viewer":
        page.evaluate("() => document.querySelector('.deckview li.row').click()")
        page.locator(".cardview.open .acts").wait_for()
        return ".cardview.open"
    if what == "question":
        page.evaluate(
            "() => { window.MtgBox.confirm({ title: 'Remove 2 copies?', text: 'Really?', ok: 'Go' }); }"
        )
        return ".mtgbox-scrim .mtgbox"
    if what == "custom card box":
        page.evaluate("() => document.querySelector('.lp .tr[data-row] .kebab').click()")
        page.locator(".ctxmenu [role=menuitem]", has_text="Edit…").click()
        return ".mtgbox-scrim .mtgbox"
    if what == "result menu":
        page.locator(".cardgrid .nm .kebab").first.click()
        page.locator(".ctxmenu").wait_for()
        return ".ctxmenu"
    page.locator("[aria-controls=sp-filters]").first.click()
    page.locator("#sp-filters.open").wait_for()
    return "#sp-filters.open"


@pytest.mark.parametrize("mode", [None, "text"])
@pytest.mark.parametrize(
    ("path", "what", "width"),
    [
        (path, what, width)
        for path, what in (
            ("/decks/42?view=text", "card menu"),
            ("/decks/42?view=text", "deck menu"),
            ("/decks/42?view=text", "card viewer"),
            ("/decks/42?view=text", "printing picker"),
            ("/decks/42?view=text", "question"),
            ("/lists/custom", "custom card box"),
            ("/cards?q=s", "result menu"),
            ("/cards?q=s", "filter sheet"),
        )
        for width in ((360, 412) if what == "filter sheet" else (360, 412, 673, 1280))
    ],
)
def test_a_message_covers_no_control_of_an_open_pop_up(
    go, path: str, what: str, width: int, mode: str | None
) -> None:
    page = go(path, width, 800)
    _scale(page, mode)
    page.evaluate(SAY, "Saved before.")
    sel = _over(page, what)
    settled(page)
    poll(page, lambda: page.evaluate(COVERED, sel) == [])
    for text in ("Saved.", LONG_ERROR):
        page.evaluate(SAY, text)
        quiet(page)
        assert page.evaluate(COVERED, sel) == [], text
    page.locator(".toast .close").last.evaluate("(e) => e.click()")
    quiet(page)
    assert page.locator(".toast").count() == 0
    assert not page.evaluate("() => document.documentElement.classList.contains('toast-room')")


@pytest.mark.parametrize("width", [360, 1280])
def test_a_step_in_the_card_menu_leaves_the_menu_free_and_in_place(go, width: int) -> None:
    page = go("/decks/42?view=text", width, 800)
    held = []
    page.route("**/api/v1/decks/42/edit", lambda r: held.append(r))
    menu = _menu_of(page, "Cultivate")
    before = menu.locator(".step").last.evaluate(RECT)
    menu.locator(".step").last.click()
    page.locator(".deck-toast", has_text="Saving").wait_for()
    quiet(page)
    assert page.evaluate(COVERED, ".ctxmenu") == []
    assert menu.locator(".step").last.evaluate(RECT) == before
    for r in held:
        r.abort()


SAY_TOO = """(text) => { const n = document.createElement('div'); n.className = 'toast cards-toast error';
  const m = document.createElement('span'); m.className = 'msg'; m.textContent = text;
  const b = document.createElement('button'); b.type = 'button'; b.className = 'btn';
  b.textContent = 'Try again'; n.append(m, b); document.body.append(n); }"""


@pytest.mark.parametrize(
    ("path", "what", "width", "height", "mode"),
    [
        ("/decks/42?view=text", "deck menu", 360, 800, None),
        ("/decks/42?view=text", "card viewer", 740, 360, "text"),
        ("/cards?q=s", "result menu", 412, 915, "text"),
        ("/lists/custom", "custom card box", 1280, 800, None),
    ],
)
def test_two_messages_cover_no_control_of_an_open_pop_up(
    go, path: str, what: str, width: int, height: int, mode: str | None
) -> None:
    page = go(path, width, height)
    _scale(page, mode)
    sel = _over(page, what)
    page.evaluate(SAY, LONG_ERROR)
    page.evaluate(SAY_TOO, "Saving Cultivate: 2 copies…")
    quiet(page)
    assert page.evaluate(COVERED, sel) == []


def test_a_message_covers_no_row_of_a_menu_in_the_top_bar(go) -> None:
    page = go("/decks/42?view=text", 412, 915)
    _scale(page, "text")
    page.locator(".tabbar details.more > summary, header details > summary").last.click()
    page.wait_for_function("() => document.querySelector('details[open] > .menu')")
    page.evaluate(SAY, LONG_ERROR)
    quiet(page)
    assert page.evaluate(COVERED, "details[open] > .menu") == []


def test_a_pop_up_takes_its_place_again_once_the_message_is_gone(go) -> None:
    page = go("/lists/custom", 360, 640)
    _scale(page, "text")
    _over(page, "custom card box")
    quiet(page)
    body = page.locator(".mtgbox-scrim .mtgbox")
    look = (
        "(e) => [e.offsetHeight, ...[e, ...e.querySelectorAll('*')].map((x) => x.scrollTop)"
        ".filter((y) => y > 0)]"
    )
    body.evaluate(
        "(e) => { const a = e.querySelector('#f-su'); a.focus({ preventScroll: true });"
        " a.scrollIntoView({ block: 'end' }); }"
    )
    before = body.evaluate(look)
    page.evaluate(SAY, LONG_ERROR)
    quiet(page)
    assert body.evaluate("(e) => e.offsetHeight") < before[0]
    page.locator(".toast .close").evaluate("(e) => e.click()")
    quiet(page)
    assert body.evaluate(look) == before


@pytest.mark.parametrize("texts", [[LONG_ERROR], [LONG_ERROR, "Saving Cultivate: 2 copies…"]])
def test_every_button_of_the_viewer_can_be_reached_in_a_low_window_with_a_message(go, texts) -> None:
    page = go("/decks/42?view=text", 740, 360)
    _scale(page, "text")
    _over(page, "card viewer")
    for text, how in zip(texts, (SAY, SAY_TOO), strict=False):
        page.evaluate(how, text)
    quiet(page)
    got = page.evaluate(
        "() => [...document.querySelectorAll('.cardview.open button, .cardview.open a[href]')]"
        ".filter((b) => b.getClientRects().length).filter((b) => {"
        " b.scrollIntoView({ block: 'center' }); const r = b.getBoundingClientRect();"
        " const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);"
        " return !hit || !b.contains(hit); }).map((b) => b.textContent.trim() || b.ariaLabel)"
    )
    assert got == []


@pytest.mark.parametrize("mode", [None, "text"])
def test_a_message_never_covers_the_field_someone_types_in(go, mode: str | None) -> None:
    page = go("/decks/42?view=text", 360, 640)
    page.route(re.compile(r"=so$"), lambda route: route.abort())
    _scale(page, mode)
    field = page.locator("#quick")
    field.evaluate("(e) => e.scrollIntoView({ block: 'end' })")
    field.press_sequentially("so")
    for how, text in ((SAY, LONG_ERROR), (SAY_TOO, "Saved.")):
        page.evaluate(how, text)
        quiet(page)
        hit = field.evaluate(
            "(e) => { const r = e.getBoundingClientRect(); return [.1, .5, .9].map((x) =>"
            " document.elementFromPoint(r.left + r.width * x, r.top + r.height / 2) === e); }"
        )
        assert hit == [True, True, True], text


@pytest.mark.parametrize("two", [False, True])
@pytest.mark.parametrize("late", [False, True])
@pytest.mark.parametrize(("view", "top"), [("text", 116), ("text", 286), ("stacks", 286)])
def test_a_message_covers_neither_the_add_field_nor_its_suggestions(
    go, view: str, top: int, late: bool, two: bool
) -> None:
    page = go(f"/decks/42?view={view}", 360, 640)
    _scale(page, "text")
    field = page.locator("#quick")
    field.evaluate("(e, top) => window.scrollBy(0, e.getBoundingClientRect().top - top)", top)
    if late:
        page.evaluate(SAY, LONG_ERROR)
    field.press_sequentially("so")
    page.locator(".suggest-list li").first.wait_for()
    if not late:
        page.evaluate(SAY, LONG_ERROR)
    if two:
        page.evaluate(SAY_TOO, "Saving Cultivate: 2 copies…")
    settled(page)
    over = (
        "() => { const over = [...document.querySelectorAll('.toast')].map((n) => n.getBoundingClientRect());"
        " return [...document.querySelectorAll('#quick, .suggest-list')]"
        ".filter((e) => e.getClientRects().length).filter((e) => { const r = e.getBoundingClientRect();"
        " return over.some((n) => r.top < n.bottom && n.top < r.bottom); }).map((e) => e.id || 'list'); }"
    )
    poll(page, lambda: page.evaluate(over) == [])
    quiet(page)
    got = page.evaluate(over)
    clear = page.evaluate(
        "() => { const f = document.querySelector('#quick').getBoundingClientRect();"
        " const s = [...document.querySelectorAll('.suggest-list')]"
        ".filter((e) => e.getClientRects().length)[0].getBoundingClientRect();"
        " return s.height >= 60 && (s.top >= f.bottom - 1 || s.bottom <= f.top + 1); }"
    )
    assert clear
    assert got == []


@pytest.mark.parametrize("what", ["card viewer", "card menu", "deck menu"])
def test_three_messages_stay_apart_in_a_low_window(go, what: str) -> None:
    page = go("/decks/42?view=text", 740, 360)
    _scale(page, "text")
    sel = _over(page, what)
    page.evaluate(SAY, LONG_ERROR)
    page.evaluate(SAY_TOO, "Saving Cultivate: 2 copies…")
    page.evaluate(SAY_TOO, "The connection is lost.")
    quiet(page)
    assert page.evaluate(COVERED, sel) == []
    assert page.locator(sel).last.evaluate("(e) => e.getBoundingClientRect().top") >= 0
    rects = sorted((n.evaluate(RECT) for n in page.locator(".toast").all()), key=lambda r: r[1])
    assert rects[-1][3] <= 360, rects
    assert all(a[3] <= b[1] for a, b in zip(rects, rects[1:], strict=False)), rects


def test_a_message_covers_no_row_of_the_wide_top_bars_menu(go) -> None:
    page = go("/decks/42?view=text", 900, 420)
    page.locator("details.navmore > summary").click()
    page.locator("details.navmore[open] > .menu").wait_for()
    page.evaluate(SAY, LONG_ERROR)
    quiet(page)
    assert page.evaluate(COVERED, "details[open] > .menu") == []


def test_a_message_leaves_the_field_when_the_page_scrolls(go) -> None:
    page = go("/decks/42?view=text", 360, 640)
    field = page.locator("#quick")
    page.add_style_tag(content="body{padding-top:700px!important}")
    field.evaluate("(e) => window.scrollBy(0, e.getBoundingClientRect().top - 100)")
    field.evaluate("(e) => e.focus({ preventScroll: true })")
    page.evaluate(SAY, LONG_ERROR)
    settled(page)
    note = page.locator(".toast")
    target = note.evaluate(RECT)[1] + 10
    page.evaluate(
        "(y) => { const f = document.querySelector('#quick');"
        " window.scrollBy(0, f.getBoundingClientRect().top - y); }",
        target,
    )

    def apart() -> bool:
        at, over = field.evaluate(RECT), note.evaluate(RECT)
        return at[3] <= over[1] or at[1] >= over[3]

    poll(page, apart)
    at, over = field.evaluate(RECT), note.evaluate(RECT)
    assert abs(at[1] - target) <= 2, (at, target)
    assert at[3] <= over[1] or at[1] >= over[3], (at, over)
