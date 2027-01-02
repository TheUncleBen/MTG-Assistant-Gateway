from __future__ import annotations

import pytest

from . import ui_matrix as M
from .test_look_points_browser import custom_cards, site, visit
from .waits import poll, redrawn, resize, settled, still

pytest.importorskip("playwright")

__all__ = ["custom_cards", "site", "visit"]

LINES = """(e) => { const r = document.createRange(), w = document.createTreeWalker(e, 4), out = [];
  for (let n; (n = w.nextNode());) for (const m of n.nodeValue.matchAll(/[^\\s\\u00a0]+/g)) {
    r.setStart(n, m.index); r.setEnd(n, m.index + m[0].length);
    const q = r.getClientRects()[0]; if (!q) continue;
    const l = out.at(-1);
    if (l && Math.abs(l.at - q.top) < q.height / 2) l.words.push(m[0]);
    else out.push({at: q.top, words: [m[0]]}); }
  return out.map((l) => l.words); }"""


@pytest.mark.parametrize("width", [360, 1280])
def test_the_number_of_a_proposal_stands_clear_of_its_name(visit, width: int) -> None:
    page = visit("/proposals", width, touch=width < 900)
    gaps = page.evaluate(
        """() => [...document.querySelectorAll('.ui-table .title .no')].filter((e) => e.checkVisibility())
          .map((e) => parseFloat(getComputedStyle(e).marginRight))"""
    )
    assert gaps and min(gaps) >= 4, gaps


@pytest.mark.parametrize("width", [360, 1280])
def test_a_number_kept_with_its_unit_looks_like_the_words_round_it(visit, width: int) -> None:
    page = visit("/history/reports/r1", width, touch=width < 900)
    odd = page.evaluate(
        """() => [...document.querySelectorAll('main .glue')].filter((e) => {
          const a = getComputedStyle(e), b = getComputedStyle(e.parentElement);
          return a.fontSize !== b.fontSize || a.color !== b.color || a.fontWeight !== b.fontWeight;
        }).map((e) => e.textContent)"""
    )
    assert page.locator("main .glue").count() and not odd, odd


@pytest.mark.parametrize("width", [360, 412])
def test_the_export_field_fills_its_box_on_a_phone(visit, width: int) -> None:
    page = visit("/decks/42/export", width)
    page.locator("#export .xpane textarea:visible").first.wait_for()
    settled(page)
    room = page.evaluate(
        """() => { const at = (e) => e.getBoundingClientRect();
          const t = [...document.querySelectorAll('#export .xpane textarea')].find((e) => e.offsetWidth);
          const p = t.closest('.xpane'), after = [...p.children].filter((e) => e.checkVisibility()).at(-1);
          const n = t.nextElementSibling, next = n && n.checkVisibility() ? at(n).top
            : at(p).bottom;
          return [next - at(t).bottom, at(p).bottom - at(after).bottom]; }"""
    )
    assert max(room) <= 24, room


@pytest.mark.parametrize("width", [360, 412])
def test_the_button_of_a_message_never_covers_its_words_at_large_text(visit, width: int) -> None:
    page = visit("/decks", width, 2)
    got = page.evaluate(
        """() => { const t = document.createElement('div'); t.className = 'toast deck-toast error show';
          t.innerHTML = '<span class="msg">' + 'The change was not saved. '.repeat(60) + '</span>' +
            '<span class="acts"><button type="button" class="btn">Try again</button></span>' +
            '<button type="button" class="close icon-only">x</button>';
          t.style.maxHeight = '320px'; document.body.append(t); t.scrollTop = 60;
          const a = t.querySelector('.acts').getBoundingClientRect(),
            m = t.querySelector('.msg').getBoundingClientRect();
                    return [a.top - m.top, a.left - m.left, m.right - a.right,
            m.bottom - a.top, a.bottom - t.getBoundingClientRect().bottom]; }"""
    )
    assert got[0] > 0 and max(got[1:]) <= 1, got


@pytest.mark.parametrize("words", ["Saved Sol Ring: 2 copies.", ""])
def test_a_short_message_neither_scrolls_nor_draws_a_line_under_its_words(visit, words: str) -> None:
    page = visit("/decks/42", 360, 2)
    got = page.evaluate(
        """(words) => { const t = document.createElement('div'); t.className = 'toast deck-toast show';
          t.innerHTML = '<span class="msg">' + (words || 'Not saved.') + '</span><span class="acts">' +
            (words ? '' : '<button type="button" class="btn">Undo</button>') + '</span>' +
            '<button type="button" class="close icon-only">x</button>';
          document.body.append(t);
          const line = getComputedStyle(t.querySelector('.acts')).boxShadow;
          return [t.scrollHeight - t.clientHeight, words ? line : 'none']; }""",
        words,
    )
    assert got == [0, "none"], got


def test_the_button_of_a_long_message_is_whole_at_normal_text(visit) -> None:
    page = visit("/decks/42", 360)
    out = page.evaluate(
        """() => { const t = document.createElement('div'); t.className = 'toast deck-toast error show';
          t.innerHTML = '<span class="msg">' + 'The change was not saved. '.repeat(60) + '</span>' +
            '<span class="acts"><button type="button" class="btn">Try again</button></span>';
          t.style.maxHeight = '320px'; document.body.append(t);
          const end = (e) => e.getBoundingClientRect().bottom;
          return end(t.querySelector('.btn')) - end(t) + 1; }"""
    )
    assert out <= 0, out


@pytest.mark.parametrize("path", ["/decks", "/cards?q=a"])
def test_the_sort_icon_stands_clear_of_its_field_on_a_phone(visit, path: str) -> None:
    page = visit(path, 360)
    gaps = page.evaluate(
        """() => [...document.querySelectorAll('.spanel .rbar .g.sort')].filter((e) => e.checkVisibility())
          .map((e) => parseFloat(getComputedStyle(e).columnGap))"""
    )
    assert gaps and min(gaps) >= 4, gaps


@pytest.mark.parametrize("width", [344, 360, 412])
def test_the_name_of_an_assistant_is_never_split(visit, width: int) -> None:
    page = visit("/install", width, 2)
    settled(page)
    redrawn(page)
    lines = page.locator(".yrow .lbl", has_text="terminal").first.evaluate(LINES)
    assert lines[0][:2] == ["Claude", "Code"] and len(lines[-1]) > 1, lines


def test_the_name_of_a_row_never_ends_with_one_word_alone(visit) -> None:
    page = visit("/account/details", 360, 2)
    page.locator(".yrow .lbl").first.evaluate("(e) => { e.textContent = 'Your Archidekt lists'; }")
    settled(page)
    redrawn(page)
    lines = page.locator(".yrow .lbl").first.evaluate(LINES)
    assert len(lines) == 1 or len(lines[-1]) > 1, lines


@pytest.mark.parametrize(("width", "height"), [(360, 560), (360, 640), (412, 740)])
def test_the_export_field_keeps_a_limit_where_its_buttons_are_not_pinned(
    visit, width: int, height: int
) -> None:
    page = visit("/decks/42/export", width, 2)
    resize(page, {"width": width, "height": height})
    settled(page)
    redrawn(page)
    tall = page.evaluate(
        """() => [...document.querySelectorAll('#export .xpane textarea')].filter((e) => e.offsetWidth)
          .map((e) => [!!e.closest('.mtgbox.flow:not(.pins)'), e.offsetHeight / innerHeight,
            e.scrollHeight - e.clientHeight])"""
    )
    assert tall
    for whole, part, hidden in tall:
        assert part <= 0.6 if whole else hidden <= 2, tall


@pytest.mark.parametrize("text", [1, 2])
def test_the_dot_between_two_facts_stands_in_the_middle(visit, text: float) -> None:
    page = visit("/decks", 1280, text, touch=False)
    left, right = page.evaluate(
        """() => { const p = document.createElement('div'); p.className = 'ui-dots';
          p.innerHTML = '<span>34 lands</span><span>Avg MV 3.2</span>';
          document.querySelector('main').prepend(p);
          const s = getComputedStyle(p.firstChild, '::after'), g = parseFloat(getComputedStyle(p).columnGap);
          const by = parseFloat(s.marginLeft), dot = parseFloat(s.width);
          return [by, g - by - dot]; }"""
    )
    assert left > 0 and abs(left - right) <= 3, (left, right)


@pytest.mark.parametrize(("width", "text"), [(360, 1), (1280, 2)])
def test_a_tile_of_a_report_leaves_no_word_alone_on_a_line(visit, width: int, text: float) -> None:
    page = visit("/history/reports/r1", width, text, touch=width < 900)
    settled(page)
    redrawn(page)
    parts = page.evaluate(
        f"""() => [...document.querySelectorAll('.wdg .tx')].filter((e) => e.checkVisibility())
          .flatMap((e) => e.matches('.ui-dots') ? [...e.children] : [e]).map({LINES})"""
    )
    alone = [p for p in parts if len(p) > 1 and len(p[-1]) == 1]
    assert parts and not alone, alone


def test_the_kind_of_an_alert_stays_on_the_line_of_its_dot(visit) -> None:
    page = visit("/decks", 360, 2)
    page.locator("[data-bell]:visible").first.click()
    page.locator(".mtgbox .al-row .al-type").first.wait_for()
    page.evaluate(
        """() => { const r = document.querySelector('.mtgbox .al-row');
          r.querySelector('.al-type').textContent = 'Price drop';
          if (!r.querySelector('.al-kebab, .al-menu'))
            r.insertAdjacentHTML('beforeend', '<button type="button" class="kebab al-kebab"></button>'); }"""
    )
    settled(page)
    redrawn(page)
    got = page.locator(".al-row:has(.al-kebab, .al-menu) .al-type").evaluate_all(f"(a) => a.map({LINES})")
    assert got and all(len(lines) == 1 for lines in got), got


@pytest.mark.parametrize("width", [360, 1280])
def test_the_menu_dots_of_a_stack_use_the_first_line_with_room(visit, width: int) -> None:
    page = visit("/decks/42?view=stacks", width, 2, touch=width < 900)
    settled(page)
    redrawn(page)
    got = page.evaluate(
        """() => [...document.querySelectorAll('.stackhead')].filter((h) => h.checkVisibility()).map((h) => {
          const k = h.querySelector('.kebab').getBoundingClientRect(), g = document.createRange();
          g.selectNodeContents(h.querySelector('.meta'));
          const m = g.getBoundingClientRect(), room = h.getBoundingClientRect().width - m.width - 12;
          return [h.innerText.split('\\n')[0], room >= k.width, k.top < m.bottom]; })"""
    )
    assert got and all(beside for _, fits, beside in got if fits), got


def test_the_rows_of_a_goldfish_hand_start_at_the_left_edge(visit) -> None:
    page = visit("/decks/42/goldfish", 1280, touch=False)
    got = page.evaluate(
        """() => { const r = document.createElement('div'); r.className = 'gf-row';
          r.innerHTML = '<div style="height:20px"></div>'.repeat(20);
          document.querySelector('main').append(r);
          return r.firstChild.getBoundingClientRect().left - r.getBoundingClientRect().left; }"""
    )
    assert got <= 1, got


@pytest.mark.parametrize("text", [1, 2])
def test_words_start_at_one_place_in_every_kind_of_field(visit, text: float) -> None:
    page = visit("/decks", 360, text)
    got = page.evaluate(
        """() => { const p = document.createElement('div');
          p.innerHTML = '<input type="text"><textarea></textarea><select><option>a</option></select>';
          document.querySelector('main').prepend(p);
          return [...p.querySelectorAll('input, textarea, select')]
            .map((e) => parseFloat(getComputedStyle(e).paddingLeft)); }"""
    )
    assert max(got) - min(got) <= 1, got


def test_every_tab_of_the_export_box_is_wide_enough_for_a_finger(visit) -> None:
    page = visit("/decks/42/export", 360)
    settled(page)
    wide = page.locator("#export .hubseg > :visible").evaluate_all(
        "(a) => a.map((e) => e.getBoundingClientRect().width)"
    )
    assert wide and min(wide) >= 44, wide


def test_a_colon_after_a_link_is_drawn_once_before_a_number_with_its_unit(visit) -> None:
    page = visit("/reports", 1280, touch=False)
    page.evaluate(
        """() => document.querySelector('main').insertAdjacentHTML('afterbegin',
          "<div class='wdg' id='probe'><span class='det'><span class='tx'><a href='/x'>Liesa Test Deck</a>" +
          ": 2 of 5 games played</span></span></div>")"""
    )
    settled(page)
    redrawn(page)
    words = " ".join(page.locator("#probe").inner_text().split())
    assert words == "Liesa Test Deck: 2 of 5 games played", words


@pytest.mark.parametrize("width", [270, 280])
def test_a_title_never_leaves_a_short_word_alone_in_its_middle(visit, width: int) -> None:
    page = visit("/reports", 412, 2)
    got = page.evaluate_handle(
        """(w) => { const h = document.createElement('h2'); h.style.width = w + 'px';
          h.textContent = "Report “Liesa Test Deck” to Archidekt's moderators";
          document.querySelector('main').prepend(h); return h; }""",
        width,
    )
    settled(page)
    redrawn(page)
    lines = got.evaluate(LINES)
    assert len(lines) > 1 and all(line != ["to"] for line in lines), lines


def test_the_dot_of_a_stacks_count_never_starts_a_line_beside_the_menu_dots(visit) -> None:
    page = visit("/decks/42?view=stacks", 320, 32 / 14)
    settled(page)
    redrawn(page)
    got = page.locator(".stackhead .meta").evaluate_all(f"(a) => a.flatMap({LINES})")
    assert got and all(line[0] != "·" for line in got), got


def test_the_menu_dots_beside_a_cards_type_are_level_with_its_first_line(visit) -> None:
    page = visit("/cards?q=s", 834, 2)
    page.evaluate("() => { document.documentElement.dataset.cardSize = 's'; }")
    settled(page)
    redrawn(page)
    got = page.evaluate(
        """() => [...document.querySelectorAll('.cardgrid .ww-trail')].map((k) => {
          const li = k.closest('li'), g = document.createRange(), a = k.getBoundingClientRect();
          const rows = [li.querySelector('.ww-room'), k.previousElementSibling].filter(Boolean).map((e) => {
            g.selectNodeContents(e); return g.getClientRects()[0]; });
          const q = rows.find(Boolean);
          if (!q) return null;
          return Math.abs(a.top + a.bottom - q.top - q.bottom) / 2; })"""
    )
    beside = [off for off in got if off is not None]
    assert len(beside) >= 4 and max(beside) <= 4, got


@pytest.mark.parametrize("text", [1, 2])
@pytest.mark.parametrize("size", [(360, 640), (390, 844), (412, 900)])
def test_a_message_of_the_deck_page_ends_above_the_menu_at_the_bottom(
    visit, size: tuple[int, int], text: float
) -> None:
    page = visit("/decks/42", size[0], text)
    resize(page, {"width": size[0], "height": size[1]})
    got = page.evaluate(
        """() => { const t = document.createElement('div'); t.className = 'toast deck-toast error show';
          t.innerHTML = '<span class="msg">Removal not saved.</span>' +
            '<span class="acts"><button type="button" class="btn">Try again</button></span>' +
            '<button type="button" class="close icon-only">x</button>';
          document.body.append(t);
          const tabs = [...document.querySelectorAll('.tabbar a')].filter((a) => a.checkVisibility());
          return [t.getBoundingClientRect().bottom, tabs.map((a) => { const q = a.getBoundingClientRect();
            const at = document.elementFromPoint(q.x + q.width / 2, q.y + q.height / 2);
            return [q.top, a.contains(at)]; })]; }"""
    )
    assert got[1] and all(free and got[0] <= top for top, free in got[1]), got


@pytest.mark.parametrize("path", ["/lists/templates", "/lists/custom"])
@pytest.mark.parametrize("width", [360, 412])
def test_the_switch_of_the_lists_stands_clear_of_the_button_above(visit, path: str, width: int) -> None:
    page = visit(path, width, 2)
    got = page.evaluate(
        """() => { const at = (e) => e.getBoundingClientRect(), t = document.querySelector('.lp-tabs'),
          h = t.previousElementSibling, last = Math.max(...[...h.querySelectorAll('*')]
            .filter((e) => e.checkVisibility() && at(e).height).map((e) => at(e).bottom));
          return at(t).top - last; }"""
    )
    assert got >= 20, got


CHANGES = """async (e) => { let n = 0;
  const watch = new MutationObserver((all) => { n += all.length; });
  watch.observe(e, {subtree: true, childList: true, characterData: true});
  for (let i = 0; i < 20; i++) await new Promise(requestAnimationFrame);
  return n; }"""


@pytest.mark.parametrize("width", [360, 1280])
def test_the_type_on_an_empty_picture_place_never_ends_with_one_word_alone(
    site, custom_cards, width: int
) -> None:
    base, sid = custom_cards
    context = site[2].new_context(viewport={"width": width, "height": 800})
    try:
        context.add_cookies([{"name": "mtg_session", "value": sid, "url": base}])
        page = context.new_page()
        M.open_page(page, base + "/decks/42?view=grid")
        page.locator(".deckview .c.custom[data-card='Old Ranger']").first.click()
        kind = page.locator(".cardview .ph .ty")
        kind.wait_for()
        settled(page)
        redrawn(page)
        lines = kind.evaluate(LINES)
        changes = kind.evaluate(CHANGES)
    finally:
        context.close()
    assert lines and (len(lines) == 1 or len(lines[-1]) > 1), lines
    assert changes == 0


@pytest.mark.parametrize("width", [360, 412])
def test_the_button_of_a_long_card_menu_message_stays_in_sight(visit, width: int) -> None:
    page = visit("/cards?q=a", width, 2)
    page.evaluate(
        """() => { const b = document.createElement('button'); b.type = 'button'; b.className = 'btn';
          b.textContent = 'Try again';
          window.MtgMenu.toast('The change was not saved. '.repeat(60), {error: true, actions: [b]}); }"""
    )
    redrawn(page)
    got = page.evaluate(
        """() => { const t = document.querySelector('.cards-toast'), b = t.querySelector('.btn');
          const T = t.getBoundingClientRect(), r = b.getBoundingClientRect();
          return [T.bottom - r.bottom, r.top - T.top, r.height, T.top, innerHeight - T.bottom]; }"""
    )
    assert min(got) >= 0 and got[2] >= 44, got


@pytest.mark.parametrize("text", [1, 2])
def test_two_buttons_of_a_message_never_touch(visit, text: int) -> None:
    page = visit("/cards?q=a", 390, text)
    page.evaluate(
        """() => { const made = (words) => { const b = document.createElement('button'); b.type = 'button';
            b.className = 'btn'; b.textContent = words; return b; };
          window.MtgMenu.toast('Added.', {actions: [made('Open the watchlist'), made('Undo')]}); }"""
    )
    redrawn(page)
    a, b = page.locator(".cards-toast .btn").evaluate_all(
        "(all) => all.map((e) => e.getBoundingClientRect())"
    )
    assert b["left"] - a["right"] >= 7 or b["top"] - a["bottom"] >= 7, (a, b)


@pytest.mark.parametrize("text", [1, 2])
@pytest.mark.parametrize(
    ("path", "opener", "field"),
    [
        ("/decks/42/settings", "", "#folder_id"),
        ("/decks", "[data-new-folder]", "#mb-finside"),
        ("/decks/new", "", "#nd-folder"),
    ],
)
def test_a_wrapped_folder_name_keeps_its_indent(
    visit, path: str, opener: str, field: str, text: float
) -> None:
    page = visit(path, 360, text)
    if opener:
        page.locator(opener).first.click()
    options = page.locator(field).first.locator("option")
    options.first.wait_for(state="attached")
    options.evaluate_all(
        "(all) => { all.at(-1).text ="
        " '\\u2003' + 'Decks for the long evenings with friends '.repeat(3).trim(); }"
    )
    page.locator(field + " + .msel-btn").first.click()
    row = page.locator(".msel-list [role=option]", has_text="Decks for the long evenings")
    row.wait_for()
    settled(page)
    got = row.evaluate(
        """(e) => { const g = document.createRange(); g.selectNodeContents(e);
          const starts = [...g.getClientRects()].map((r) => Math.round(r.left));
          const flat = [...e.parentElement.children].find((o) => o.role === 'option' &&
            !o.style.getPropertyValue('--deep'));
          g.selectNodeContents(flat);
          return [starts, Math.round(g.getClientRects()[0].left)]; }"""
    )
    assert len(got[0]) > 1 and len(set(got[0])) == 1 and got[0][0] >= got[1] + 12, got


def test_the_folder_list_of_the_settings_looks_like_the_other_folder_lists(visit) -> None:
    names = (
        "os => Object.fromEntries(os.filter(o => o.value).map(o => [o.textContent.trim(), o.textContent]))"
    )
    page = visit("/decks/42/settings", 1280, 1)
    settings = page.locator("#folder_id option").evaluate_all(names)
    settings.pop("No folder", None)
    page = visit("/decks/new", 1280, 1)
    others = page.locator("#nd-folder option").evaluate_all(names)
    assert others
    assert {k: settings.get(k) for k in others} == others, (settings, others)


TWO = """() => { const made = (words) => { const b = document.createElement('button'); b.type = 'button';
    b.className = 'btn'; b.textContent = words; return b; };
  window.MtgMenu.toast('Forest added to your watchlist.',
    {actions: [made('Open the watchlist'), made('Undo')]}); }"""
DECK_TWO = """() => { const t = document.createElement('div'); t.className = 'toast deck-toast show';
  t.innerHTML = '<span class="msg">Forest added to your watchlist.</span><span class="acts">' +
    '<a class="btn" href="/watchlist">Open the watchlist</a><button type="button" class="btn">Undo</button>' +
    '</span><button type="button" class="close icon-only">x</button>';
  document.body.append(t); }"""
WORDS_SEEN = """() => { const t = document.querySelector('.cards-toast'), g = document.createRange();
  g.selectNodeContents(t.querySelector('.msg'));
  const T = t.getBoundingClientRect(), a = t.querySelector('.acts').getBoundingClientRect();
  return [...g.getClientRects()].filter((r) => r.width > 1).map((r) =>
    r.top >= T.top - 1 && r.bottom <= T.bottom + 1 && r.bottom <= a.top + 1); }"""


@pytest.mark.parametrize("size", [(480, 360), (568, 320), (320, 400), (640, 360)])
@pytest.mark.parametrize("kind", ["cards-toast", "deck-toast"])
def test_a_message_with_two_buttons_shows_its_words_in_a_low_window(
    visit, size: tuple[int, int], kind: str
) -> None:
    page = visit("/cards?q=a" if kind == "cards-toast" else "/decks/42", size[0], 2)
    resize(page, {"width": size[0], "height": size[1]})
    page.evaluate(TWO if kind == "cards-toast" else DECK_TWO)
    still(page)
    seen = page.evaluate(WORDS_SEEN.replace("cards-toast", kind))
    assert seen and all(seen), seen
    last = page.locator(f".{kind} .btn").last
    last.scroll_into_view_if_needed()
    end = page.locator(f".{kind}").evaluate("(t) => t.getBoundingClientRect().bottom")
    assert last.evaluate("(b) => b.getBoundingClientRect().bottom") <= end + 1
    page.evaluate("() => window.dispatchEvent(new Event('resize'))")
    page.wait_for_timeout(450)
    still(page)
    assert last.evaluate("(b) => b.getBoundingClientRect().bottom") <= end + 1


@pytest.mark.parametrize("answer", ["signed out", "busy"])
def test_shared_messages_keep_their_button_in_the_same_place(visit, answer: str) -> None:
    page = visit("/cards?q=a", 320, 2)
    page.route(
        "**/api/v1/none",
        lambda r: r.fulfill(
            status=401 if answer == "signed out" else 503,
            headers={"Retry-After": "5", "X-MTG-Busy": "0" if answer == "signed out" else "1"},
            content_type="application/json",
            body='{"ok":false,"error":"%s"}' % ("unauthenticated" if answer == "signed out" else "busy"),
        ),
    )
    page.evaluate("() => { fetch('/api/v1/none').catch(() => 0); }")
    page.locator(".cards-toast .acts .btn").wait_for(timeout=5000)


@pytest.mark.parametrize("size", [(320, 400), (480, 360)])
def test_a_message_with_one_button_keeps_it_in_sight_in_a_low_window(visit, size: tuple[int, int]) -> None:
    page = visit("/cards?q=a", size[0], 2)
    resize(page, {"width": size[0], "height": size[1]})
    page.evaluate(
        """() => { const b = document.createElement('button'); b.type = 'button';
          b.className = 'btn'; b.textContent = 'Try again'; window.MtgMenu.toast(
            'The gateway is busy right now. Nothing was changed; try again.',
            {error: true, actions: [b]}); }"""
    )
    redrawn(page)
    low = page.evaluate(
        """() => document.querySelector('.cards-toast').getBoundingClientRect().bottom -
          document.querySelector('.cards-toast .btn').getBoundingClientRect().bottom"""
    )
    assert low >= 0, low


@pytest.mark.parametrize("size", [(320, 568), (360, 560)])
def test_a_long_message_with_two_buttons_shows_words_and_buttons_together(
    visit, size: tuple[int, int]
) -> None:
    page = visit("/decks/42", size[0], 2)
    resize(page, {"width": size[0], "height": size[1]})
    page.evaluate(
        DECK_TWO.replace(
            "Forest added to your watchlist.",
            "Saved. Snapshot kept under History. The deck now breaks its format\\'s rules: "
            "the deck would have 99 cards, not 100.",
        )
        .replace("Open the watchlist", "Undo")
        .replace(">Undo</button>", ">History</button>")
    )
    redrawn(page)
    assert sum(page.evaluate(WORDS_SEEN.replace("cards-toast", "deck-toast"))) >= 3
    low = page.evaluate(
        """() => document.querySelector('.deck-toast').getBoundingClientRect().bottom -
          [...document.querySelectorAll('.deck-toast .btn')].pop().getBoundingClientRect().bottom"""
    )
    assert low >= 0, low


COUNT_LINES = """() => [...document.querySelectorAll('.deckview.stacks .stackhead')]
  .filter((h) => h.offsetWidth).map((h) => {
    const e = h.querySelector('.meta'), g = document.createRange(); g.selectNodeContents(e);
    const now = new Set([...g.getClientRects()].map((r) => Math.round(r.bottom / 8))).size;
    const c = e.cloneNode(true); c.className = e.className.replace(/ww-\\S+/g, '');
    c.style.cssText = 'white-space:nowrap;position:absolute;width:max-content;padding:0'; h.append(c);
    const wide = c.getBoundingClientRect().width; c.remove();
    return [h.innerText.replace(/\\s+/g, ' '), now, wide <= h.clientWidth ? 1 : 2]; })"""


@pytest.mark.parametrize("size", ["", "m"])
@pytest.mark.parametrize("width", [412, 673, 1280])
def test_the_count_line_of_a_stack_is_not_broken_by_its_menu_button(visit, width: int, size: str) -> None:
    page = visit("/decks/42?view=stacks", width, 2, touch=width < 900, size=size)
    settled(page)
    seen = page.evaluate(COUNT_LINES)
    assert seen and all(now <= alone for _, now, alone in seen), seen


FORMAT_ROWS = """() => { const p = document.querySelector('.fmts-pick[open] .pickm-pop');
          const q = p.getBoundingClientRect();
          const rows = [...p.querySelectorAll('label')].map((l) => l.getBoundingClientRect());
          const end = q.top + p.clientTop + p.clientHeight;
          const low = Math.min(end, innerHeight, p.closest('.body').getBoundingClientRect().bottom);
          return {whole: rows.filter((r) => r.top >= q.top - 1 && r.bottom <= low).length,
            cut: rows.filter((r) => r.top < low - 8 && r.bottom > low + 8).length}; }"""


def test_the_opened_format_list_can_be_seen(visit) -> None:
    page = visit("/decks/new-package", 360)
    resize(page, {"width": 360, "height": 764})
    page.locator(".fmts-pick > summary").first.click()
    settled(page)

    def shown() -> bool:
        seen = page.evaluate(FORMAT_ROWS)
        return seen["whole"] >= 4 and seen["cut"] == 1

    poll(page, shown)


WORDS_IN_FADE = """() => { 
  const b = [...document.querySelectorAll('.mtgbox')].find((e) => e.offsetWidth), g = document.createRange();
  const mask = getComputedStyle(b).maskImage.match(/100% - ([\\d.]+)px/);
  const at = (e) => e.getBoundingClientRect();
  const end = at(b).bottom, clear = end - (mask ? parseFloat(mask[1]) : 0);
  return [...b.querySelectorAll('.acts button, .acts a')].filter((e) => e.offsetWidth && at(e).bottom <= end)
    .map((e) => { g.selectNodeContents(e); return [e.innerText.trim(), at(g).bottom, clear]; }); }"""


@pytest.mark.parametrize("height", [764, 770])
def test_the_words_of_a_whole_button_never_stand_in_the_fade_of_a_box(visit, height: int) -> None:
    page = visit("/watchlist?box=newlist", 360, 2)
    resize(page, {"width": 360, "height": height})
    settled(page)
    seen = page.evaluate(WORDS_IN_FADE)
    assert len(seen) == 2 and all(words <= clear for _, words, clear in seen), seen
