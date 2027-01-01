from __future__ import annotations

import re

import pytest

from mtg_gateway import smallpage

from .test_popup_layout_browser import _scale, go, pages  # noqa: F401
from .waits import open_page, quiet, redrawn, resize, still

PUT_HTML = """(html) => { document.getElementById('probe')?.remove(); const d = document.createElement('div');
  d.id = 'probe'; d.innerHTML = html; document.querySelector('main').prepend(d); scrollTo(0, 0); }"""
AT = """(sels) => sels.map((q) => { const r = document.querySelector(q).getBoundingClientRect();
  return {l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height}; })"""


def _put(page, html: str) -> None:
    page.evaluate(PUT_HTML, html)
    still(page)
    redrawn(page)


@pytest.mark.parametrize(
    "html",
    [
        "<p class='notice'>Short words. <a class='btn' href='#'>Try again</a></p>",
        "<p class='notice warn'>Short words. <a class='btn' href='#'>Try again</a></p>",
        (
            "<div class='panel'><p>Words.</p><div class='ui-actions'><a class='btn' "
            "href='#'>Go</a></div></div>"
        ),
        ("<div class='ui-card'><p>Words.</p><div class='actions'><a class='btn' href='#'>Go</a></div></div>"),
    ],
)
@pytest.mark.parametrize("width,mode", [(884, None), (1280, "browser")])
def test_a_lone_button_of_a_notice_or_a_panel_stands_at_the_right(
    go,  # noqa: F811
    html: str,
    width: int,
    mode: str | None,
) -> None:
    page = go("/decks", width)
    _scale(page, mode)
    _put(page, html)
    home, button = page.evaluate(AT, ["#probe > *", "#probe .btn"])
    pad = page.evaluate(
        "() => parseFloat(getComputedStyle(document.querySelector('#probe > *')).paddingRight)"
    )
    assert button["w"] < home["w"] * 0.6, (home, button)
    assert home["r"] - pad - button["r"] <= 3, (home, button)


@pytest.mark.parametrize("width,mode", [(360, None), (360, "text"), (800, None), (800, "text"), (1280, None)])
def test_the_buttons_of_a_small_page_stand_bottom_right_the_main_one_last(
    go,  # noqa: F811
    width: int,
    mode: str | None,
) -> None:
    page = go("/decks", width)
    main = smallpage.button("Try again", "/x", primary=True)
    one = smallpage.HEAD + smallpage.panel("Sign-in failed", smallpage.p("Some words."), main)
    two = smallpage.HEAD + smallpage.panel(
        "Sign-in failed", smallpage.p("Some words."), main + smallpage.home()
    )
    page.evaluate("(h) => { document.querySelector('main').innerHTML = h; }", one)
    _scale(page, mode)
    home, button = page.evaluate(AT, [".sio-p", ".sio-p .ui-actions :is(.btn, button)"])
    assert home["r"] - button["r"] < 40 and button["l"] - home["l"] > home["w"] - button["w"] - 45, (
        home,
        button,
    )
    page.evaluate("(h) => { document.querySelector('main').innerHTML = h; }", two)
    _scale(page, mode)
    yes, no = page.evaluate(
        AT, [".sio-p .ui-actions .btn-primary", ".sio-p .ui-actions :is(.btn, button):not(.btn-primary)"]
    )
    assert yes["b"] <= no["t"] + 1 or yes["l"] >= no["r"], (yes, no)
    if width == 360:
        assert yes["w"] == pytest.approx(no["w"], abs=1), (yes, no)


SAY = (
    "(t) => MtgCardMenu.toast(t[0], {error: true, actions: t[1] ? [MtgBox.button('Try again', 'btn')] : []})"
)


def _say(page, words: str, act: bool = False) -> None:
    page.evaluate(SAY, [words, act])
    page.locator(".toast .msg").first.wait_for()
    still(page)
    redrawn(page)


def test_a_message_of_a_failure_has_the_red_warning_picture(go) -> None:  # noqa: F811
    page = go("/decks/45", 1280)
    _say(page, "Copying was refused by the browser.")
    got = page.evaluate(
        """() => { const s = document.querySelector('.toast > .msg svg');
          return s && [getComputedStyle(s).color, getComputedStyle(s.parentElement).color,
            s.getBoundingClientRect().width]; }"""
    )
    assert got and got[0] != got[1] and got[2] > 10, got


@pytest.mark.parametrize("width,height", [(360, 800), (1280, 800)])
def test_a_long_message_covers_at_most_half_the_screen(go, width: int, height: int) -> None:  # noqa: F811
    page = go("/decks/45", width, height)
    _scale(page, "browser")
    _say(page, "Copying was refused by the browser because of this and that. " * 14, True)
    assert page.evaluate(AT, [".toast"])[0]["h"] <= height / 2 + 2


@pytest.mark.parametrize("acts", [1, 2])
def test_no_button_of_a_message_in_a_low_window_lies_on_its_words(go, acts: int) -> None:  # noqa: F811
    page = go("/decks/45", 740, 360)
    _scale(page, "browser")
    page.evaluate(
        """(n) => { const t = document.createElement('div'); t.className = 'toast deck-toast error';
          t.innerHTML = '<span class="msg">' + 'Removal not saved. Archidekt did not answer. '.repeat(4)
            + '</span><span class="acts">' + '<button class="btn">Try again</button>'.repeat(n)
            + '</span><button class="close icon-only" type="button">\\u00d7</button>';
          document.body.append(t); }""",
        acts,
    )
    still(page)
    redrawn(page)
    seen = page.evaluate(
        """() => { const t = document.querySelector('.toast'), out = [];
          for (const at of [0, .5, 1]) { t.scrollTop = at * (t.scrollHeight - t.clientHeight);
            const r = document.createRange(); r.selectNodeContents(t.querySelector('.msg'));
            const b = [...t.querySelectorAll('.acts button')].map((e) => e.getBoundingClientRect());
            const x = t.querySelector('.close').getBoundingClientRect();
            const m = t.classList.contains('flow') ? t.getBoundingClientRect() :
              t.querySelector('.msg').getBoundingClientRect();
            for (const q of [...r.getClientRects()].filter((g) => g.top < m.bottom - 3)) for (const k of b)
              if (q.width > 1 && Math.min(q.bottom, m.bottom) > k.top + 3 && q.top < k.bottom - 3 &&
                q.right > k.left + 1)
                out.push(['words', t.className, q.top, q.bottom, k.top, k.bottom, m.bottom, at]);
            for (const k of b) if (at === 1 && x.right > k.left + 2 && x.left < k.right - 2 && x.bottom >
              k.top + 3
              && x.top < k.bottom - 3) out.push('x'); }
          return out; }"""
    )
    assert seen == []


def test_the_words_of_the_tab_bar_stay_clear_of_the_edge_of_the_screen(go) -> None:  # noqa: F811
    page = go("/decks", 360, 800)
    _scale(page, "browser")
    low = page.evaluate(
        "() => Math.min(...[...document.querySelectorAll('.tabbar .lbl')].filter((e) => e.offsetWidth)"
        ".map((e) => innerHeight - e.getBoundingClientRect().bottom))"
    )
    assert low >= 7.5, low


@pytest.mark.parametrize("width", [360, 375, 390, 412])
def test_a_row_of_chips_that_goes_on_shows_a_part_of_the_next_one(go, width: int) -> None:  # noqa: F811
    page = go("/decks", width)
    chips = "".join(
        f"<button type='button' class='ui-chip'>{w}</button>" for w in ("Any", "White", "Blue", "Black")
    )
    seen = {}
    for room in range(150, 260, 5):
        _put(page, f"<div class='ui-chips' style='width:{room}px'>{chips * 2}</div>")
        got = page.evaluate(
            """() => { const n = document.querySelector('#probe .ui-chips'), f = n.getBoundingClientRect();
              const k = [...n.children].map((c) => c.getBoundingClientRect());
              const at = k.find((c) => c.right > f.right + 1);
              return [n.scrollWidth - n.clientWidth, at ? f.right - at.left : -1]; }"""
        )
        if got[0] > 1:
            seen[room] = got[1]
    assert len(seen) > 5 and min(seen.values()) >= 8, seen


def test_stacks_at_large_text_use_the_room_beside_them(go) -> None:  # noqa: F811
    page = go("/decks/45?view=stacks", 800, 900)
    page.evaluate(
        "() => document.querySelectorAll('.stackhead .title').forEach((t) => {"
        " t.textContent = 'Counterspellsandtricksandmore'; })"
    )
    _scale(page, "text")
    still(page)
    left = page.evaluate(
        "() => new Set([...document.querySelectorAll('.deckview.stacks > .stack')].filter((x) => "
        "x.clientWidth)"
        ".map((x) => Math.round(x.getBoundingClientRect().left))).size"
    )
    assert left >= 2, left


def test_large_stacks_keep_two_columns_at_600_pixels(go) -> None:  # noqa: F811
    page = go("/decks/45?view=stacks", 600, 900)
    page.evaluate(
        "() => { document.documentElement.dataset.cardSize = 'l'; dispatchEvent(new Event('resize')); }"
    )
    still(page)
    redrawn(page)
    left = page.evaluate(
        "() => new Set([...document.querySelectorAll('.deckview.stacks > .stack')].filter((x) => "
        "x.clientWidth)"
        ".map((x) => Math.round(x.getBoundingClientRect().left))).size"
    )
    assert left == 2, left


def test_the_printings_at_large_text_use_the_room_beside_them(go) -> None:  # noqa: F811
    page = go("/decks/45?view=grid", 800, 900)
    _scale(page, "text")
    page.locator(".deckview .c[data-card]").first.click()
    page.locator(".cardview button", has_text="rinting").first.click()
    page.locator(".printpick .pptile").first.wait_for()
    free = {}
    for width in (412, 480, 599, 700, 800):
        resize(page, {"width": width, "height": 900})
        redrawn(page)
        free[width] = page.evaluate(
            """() => { const g = document.querySelector('.printpick .ppgrid'), b =
              g.parentElement.clientWidth;
              const a = [...g.querySelectorAll('.pptile')].map((x) => x.getBoundingClientRect());
              const r = a.filter((q) => Math.abs(q.top - a[0].top) < 4);
              return (b - r[r.length - 1].right + r[0].left) / b; }"""
        )
    assert max(free.values()) < 0.4, free


@pytest.mark.parametrize("width,mode", [(360, None), (360, "text"), (412, "text"), (412, None)])
def test_the_arrow_and_the_dots_of_a_list_row_stand_side_by_side(go, width: int, mode: str | None) -> None:  # noqa: F811
    page = go("/history", width)
    _scale(page, mode)
    got = page.evaluate(
        """() => [...document.querySelectorAll('.ui-table.ui-rows .tr:not(.group) .act:has(> .kebab)')]
          .filter((a) => a.getClientRects().length).map((a) => { const k = [...a.children].filter((c) =>
            c.getClientRects().length).map((c) => c.getBoundingClientRect());
            return k.length > 1 ? Math.abs((k[0].top + k[0].bottom - k[1].top - k[1].bottom) / 2) : 0; })"""
    )
    assert got and max(got) <= 2, got


def test_the_page_under_the_open_top_search_fades(go) -> None:  # noqa: F811
    page = go("/decks", 360)
    page.evaluate("() => document.body.classList.add('search-open')")
    redrawn(page)
    got = page.evaluate(
        """() => { const s = getComputedStyle(document.querySelector('.topbar .topsearch'), '::after');
          return [s.content, parseFloat(s.height), s.backgroundImage.startsWith('linear-gradient'),
            s.pointerEvents];
          }"""
    )
    assert got[0] != "none" and 16 <= got[1] <= 24 and got[2] and got[3] == "none", got


def test_text_copied_from_a_page_has_plain_hyphens(go) -> None:  # noqa: F811
    page = go("/decks", 1280)
    _put(page, "<p>A two\u2011drop deck</p>")
    got = page.evaluate(
        """() => { let kept = null; getSelection().selectAllChildren(document.querySelector('#probe p'));
          const e = new ClipboardEvent('copy', {clipboardData: new DataTransfer(), bubbles: true,
            cancelable: true});
          document.dispatchEvent(e);
          return [e.clipboardData.getData('text/plain'), e.clipboardData.getData('text/html'),
            e.defaultPrevented]; }"""
    )
    assert got[0] == "A two-drop deck" and "\u2011" not in got[1] and got[2], got


MENU = (
    "<details class='dd'><summary class='btn'>More</summary><div class='menu'>"
    + "".join(f"<a href='#{w}'>{w}</a>" for w in ("Copy as Markdown", "Download", "Delete"))
    + "</div></details>"
)


def test_the_arrow_keys_move_through_a_menu_of_a_button_with_words(go) -> None:  # noqa: F811
    page = go("/decks", 1280)
    _put(page, MENU)
    page.locator("#probe summary").click()
    page.locator("#probe summary").focus()
    seen = []
    for key in ("ArrowDown", "ArrowDown", "End", "ArrowDown", "ArrowUp", "Home"):
        page.keyboard.press(key)
        seen.append(page.evaluate("() => document.activeElement.textContent"))
    assert seen == [
        "Copy as Markdown",
        "Download",
        "Delete",
        "Copy as Markdown",
        "Delete",
        "Copy as Markdown",
    ]


def test_a_menu_beside_the_rail_keeps_clear_of_it(go) -> None:  # noqa: F811
    page = go("/decks", 884)
    _put(page, f"<div style='width:120px'>{MENU}</div>")
    page.evaluate(
        "() => { document.querySelector('#probe .menu').style.cssText = 'right:0;left:auto;width:260px'; }"
    )
    page.locator("#probe summary").click()
    redrawn(page)
    menu = page.evaluate(AT, ["#probe .menu"])[0]
    rail = page.evaluate(
        """() => { const b = [...document.querySelectorAll('.tabbar, .rail')].map((e) =>
          e.getBoundingClientRect())
          .find((q) => q.height > q.width && q.width); return b ? b.right : 0; }"""
    )
    assert rail and menu["l"] >= rail + 7.5, (menu, rail)


def test_a_menu_that_opens_below_the_screen_scrolls_into_view(go) -> None:  # noqa: F811
    page = go("/decks", 360, 700)
    _put(page, f"<div style='height:560px'></div>{MENU}")
    page.locator("#probe summary").click()
    still(page)
    redrawn(page)
    menu, bar = page.evaluate(AT, ["#probe .menu", ".tabbar"])
    assert menu["b"] <= bar["t"], (menu, bar)


@pytest.mark.parametrize("ended", [True, False])
def test_words_sent_with_an_ended_sign_in_are_still_there_after_signing_in_again(go, ended: bool) -> None:  # noqa: F811
    page = go("/decks/new", 1280)
    home = page.url
    name = page.locator("form[data-draft=newdeck] input[name=name]")
    name.fill("A name that took a while")
    page.wait_for_function("() => Object.keys(localStorage).some((k) => localStorage[k].includes('took a'))")
    page.route(
        "**/*",
        lambda r: (
            r.fulfill(status=204 if ended else 303, headers={} if ended else {"Location": "/decks"})
            if r.request.method == "POST"
            else r.continue_()
        ),
    )
    page.evaluate("() => document.querySelector('form[data-draft=newdeck]').requestSubmit()")
    if ended:
        kept = "() => Object.keys(localStorage).some((k) => localStorage[k].includes('sent'))"
        page.wait_for_function(kept)
    else:
        page.wait_for_url(re.compile(r".*/decks$"))
    page.unroute("**/*")
    if ended:
        page.route(
            "**/decks/new",
            lambda r: r.fulfill(
                response=(got := r.fetch()), body=re.sub("(name=.csrf. value=.)[^'\"]", r"\1Z", got.text())
            ),
        )
    page.goto("about:blank")
    open_page(page, home)
    quiet(page)
    assert name.input_value() == ("A name that took a while" if ended else "")


def test_a_menu_that_scrolls_ends_inside_a_row_never_on_the_line_between_two(go) -> None:  # noqa: F811
    page = go("/decks", 1280, 900)
    bad = {}
    for room in range(180, 330, 7):
        got = page.evaluate(
            """(room) => { document.querySelectorAll('.probe').forEach((n) => n.remove());
              const m = document.createElement('div'); m.className = 'menu ctxmenu probe';
              m.style.maxHeight = room + 'px';
              for (let i = 0; i < 12; i++) { const b = document.createElement('button'); b.type = 'button';
                b.setAttribute('role', 'menuitem'); b.textContent = 'Row ' + i; m.append(b); }
              document.body.append(m); MtgLayers.edges(m);
              const end = m.getBoundingClientRect().bottom - m.clientTop;
              const last = [...m.children].map((b) => b.getBoundingClientRect())
                .filter((q) => q.top < end).pop();
              return [(end - last.top) / last.height, m.offsetHeight]; }""",
            room,
        )
        if not 0.6 <= got[0] <= 0.85 or got[1] > room + 2:
            bad[room] = got
    assert bad == {}


@pytest.mark.parametrize("title,under", [("Tags", False), ("Archidekt lists and color tags", True)])
def test_the_button_of_a_page_head_goes_below_a_title_of_two_lines(go, title: str, under: bool) -> None:  # noqa: F811
    page = go("/reports", 412)
    page.evaluate("(t) => { document.querySelector('main .ui-head > h1').textContent = t; }", title)
    page.evaluate(
        """() => { const h = document.querySelector('main .ui-head');
          if (!h.querySelector('.acts')) { const a = document.createElement('div'); a.className = 'acts';
            a.innerHTML = '<a class="btn" href="#">New list</a>'; h.append(a); }
          dispatchEvent(new Event('resize')); }"""
    )
    still(page)
    redrawn(page)
    head, act = page.evaluate(AT, ["main .ui-head > h1", "main .ui-head .acts"])
    assert (act["t"] >= head["b"] - 2) is under, (head, act)


@pytest.mark.parametrize(
    "room,words", [(400, "Copy as Markdown"), (150, "Copy Markdown"), (90, "Copy as Markdown")]
)
def test_a_short_text_stands_only_where_it_saves_a_line(go, room: int, words: str) -> None:  # noqa: F811
    page = go("/history/reports/r1", 1280)
    _put(
        page,
        f"<div style='width:{room}px;font:16px/20px monospace'><button type='button' style='all:unset;"
        "display:block;white-space:normal'>Copy as Markdown</button></div>",
    )
    still(page)
    got = page.evaluate(
        "() => { const b = document.querySelector('#probe button'), s = b.querySelector('.sw-s');"
        " return (s || b).textContent; }"
    )
    assert got == words


@pytest.mark.parametrize("mode", [None, "text"])
def test_two_buttons_of_a_tile_have_one_width(go, mode: str | None) -> None:  # noqa: F811
    page = go("/reports", 884)
    _scale(page, mode)
    _put(
        page,
        "<div class='ui-widgets'><div class='wdg' style='width:240px'><div class='go'>"
        "<a class='btn' href='#'>Open report</a><a class='btn' href='#'>Deck</a></div></div></div>",
    )
    one, two = page.evaluate(AT, ["#probe .btn", "#probe .btn + .btn"])
    assert one["w"] == pytest.approx(two["w"], abs=1), (one, two)


def test_two_buttons_after_an_apply_have_one_width(go) -> None:  # noqa: F811
    page = go("/reports", 884)
    _put(
        page,
        "<div class='ui-actions'><form><button class='btn-plain'>Undo this change</button></form>"
        "<a class='btn btn-plain' href='#'>Open the deck</a></div>",
    )
    one, two = page.evaluate(AT, ["#probe form > button", "#probe a.btn"])
    assert one["w"] == pytest.approx(two["w"], abs=1) and one["t"] == pytest.approx(two["t"], abs=1), (
        one,
        two,
    )


def test_the_names_of_one_row_of_the_scroll_view_have_one_size(go) -> None:  # noqa: F811
    page = go("/decks/45?view=scroll", 412)
    _scale(page, "browser")
    still(page)
    redrawn(page)
    rows = page.evaluate(
        """() => [...document.querySelectorAll('.deckview.scroll .cards')].map((r) =>
          [...new Set([...r.querySelectorAll('.ph')].filter((b) => b.fitKey).map((b) =>
            b.style.getPropertyValue('--words') || '1'))])"""
    )
    assert any(rows) and max(len(r) for r in rows) == 1, rows


def test_a_corrected_fault_is_no_longer_said_of_its_field(go) -> None:  # noqa: F811
    page = go("/decks", 1280)
    got = page.evaluate(
        """() => { const f = document.createElement('input'); f.type = 'text';
          const b = MtgBox.open({title: 'Name', body: f, actions: []}); b.fieldError(f, 'Type a name.');
          const was = f.getAttribute('aria-describedby'); f.value = 'x';
          f.dispatchEvent(new Event('input', {bubbles: true}));
          return [!!was, f.getAttribute('aria-describedby'), f.getAttribute('aria-invalid')]; }"""
    )
    assert got == [True, None, None]


def test_a_count_beside_a_title_does_not_jump_between_two_lines(go) -> None:  # noqa: F811
    page = go("/reports", 1280)
    _scale(page, "browser")
    turns = {}
    for room in range(200, 700, 20):
        _put(
            page,
            f"<div style='width:{room}px'><h1 style='text-wrap:wrap'>Archidekt lists "
            "<span class='cn' style='white-space:normal'>2 templates</span></h1></div>",
        )
        turns[room] = page.evaluate(
            """async () => { let n = 0; const o = new MutationObserver((m) => { n += m.length; });
              o.observe(document.querySelector('#probe h1'), {subtree: true, childList: true,
                characterData: true, attributes: true});
              for (let i = 0; i < 12; i++) await new Promise((r) => requestAnimationFrame(r));
              o.disconnect(); return n; }"""
        )
    assert {r: n for r, n in turns.items() if n > 2} == {}


@pytest.mark.parametrize("width", [600, 720, 884])
def test_the_closing_note_of_alerts_takes_the_free_width(go, width: int) -> None:  # noqa: F811
    page = go("/reports", width)
    _put(
        page,
        "<div class='al-foot'><p class='muted bell-foot'>Alerts older than 30 days are taken off by "
        "themselves. Choose what reaches you under Account.</p>"
        "<a class='btn btn-plain' href='#'>Notification settings and push</a></div>",
    )
    note, foot = page.evaluate(AT, ["#probe .bell-foot", "#probe .al-foot"])
    line = page.locator("#probe .bell-foot").evaluate("(e) => parseFloat(getComputedStyle(e).lineHeight)")
    assert (note["b"] - note["t"]) / line < 2.5, (note, foot)


CLEAR = """() => { const c = document.createElement('canvas');
  const g = c.getContext('2d', {willReadFrequently: true});
  const mix = (list) => { g.clearRect(0, 0, 1, 1); 
    list.forEach((f) => { g.fillStyle = f; g.fillRect(0, 0, 1, 1); });
    return [...g.getImageData(0, 0, 1, 1).data].slice(0, 3); };
  const lum = (v) => { const [r, b, d] = v.map((x) => { x /= 255;
    return x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4; });
    return 0.2126 * r + 0.7152 * b + 0.0722 * d; };
  const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((m, n) => n - m);
    return (x + 0.05) / (y + 0.05); };
  const of = (e, k) => getComputedStyle(e)[k];
  return [...document.querySelectorAll('#probe .act')].map((e) => { const li = e.closest('li');
    const page = of(document.querySelector('.ui-head').closest('main') || document.body, 'backgroundColor');
    const row = [of(document.body, 'backgroundColor'), page, of(li, 'backgroundColor')];
    const fill = mix([...row, of(e, 'backgroundColor')]);
    return [ratio(fill, mix(row)), ratio(fill, mix([of(e, 'color')]))]; }); }"""


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_the_label_of_a_change_stands_out_from_its_row(go, theme: str) -> None:  # noqa: F811
    page = go("/reports", 884)
    page.evaluate("(t) => document.documentElement.setAttribute('data-theme', t)", theme)
    row = "<li class='{}'><span class='act'>Add</span><span class='name'>Sol Ring</span></li>"
    _put(page, "<ul class='changes'>" + "".join(row.format(k) for k in ("add", "del", "chg")) + "</ul>")
    got = page.evaluate(CLEAR)
    assert len(got) == 3 and all(fill >= 1.3 and words >= 4.5 for fill, words in got), got


def test_the_lone_button_of_an_empty_part_stands_right(go) -> None:  # noqa: F811
    page = go("/reports", 884)
    _put(
        page,
        "<div class='ui-empty panel'><p class='t'>No assistants yet</p><p class='d'>Connect one.</p>"
        "<p class='go'><a class='btn' href='#'>Guided setup</a></p></div>",
    )
    act, box = page.evaluate(AT, ["#probe .btn", "#probe .ui-empty"])
    assert box["r"] - act["r"] < 24, (act, box)
