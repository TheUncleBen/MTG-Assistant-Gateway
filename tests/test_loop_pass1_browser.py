"""The 0.7.48 loop pass 1's classes (tests/issue_rules.py IR-34 to IR-46), each on the page and
screen where the pass-1 review saw it, so none can come back unseen: a control alone on a line with
the rest of the line empty; a button worded differently by screen width; a row's chevron in a
button box; a name or value cut while its row has room; an icon touching its words or a button
dropping them at 200% text; a pinned box over 60% of its panel; a button's words on two lines or
one tile stretched under three; a badge over a name or one label twice in a row; a menu item with no
icon or a bare dash as a value; a settings row stacked though it fits one line; a phone's purpose
line over two lines. The whole matrix (tests/test_ui_matrix_browser.py) runs the same checks on
every page; these name the places the review found."""

# ruff: noqa: E501 - the probes are scripts the browser runs, kept one statement a line

from __future__ import annotations

import pytest

from . import ui_matrix as M
from .test_overflow_sweep_browser import _seed, server  # noqa: F401
from .test_scan_browser import _chromium_path
from .test_suggest_browser import Server

pytest.importorskip("playwright")


def _sweep(server: Server, paths: list[str], displays: list[str], texts: tuple[int, ...], **kw):  # noqa: F811
    if _chromium_path() == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid, pending = _seed(server)
    server.app.state.gateway.decks.archidekt_budget.per_window = 100_000
    # a few counters, so Admin: metrics draws its table's rows (the seed has none)
    import datetime as _dt

    day = _dt.datetime.now(_dt.UTC).date().isoformat()
    for kind, name, n in (
        ("api", "decks/get", 45),
        ("tool", "search_cards", 12),
        ("error", "archidekt_503", 2),
    ):
        server.db.metrics_increment(day, None, kind, name, n)
    disp = [d for d in M.DISPLAYS if d.key in displays]
    paths = [p.replace("PENDING", pending) for p in paths]
    return M.sweep(server, sid, paths, displays=disp, themes=("light",), texts=texts, menus=False, **kw)


# (page, screen, text size, the kind that found it in pass 1)
CASES = [
    # P1 (IR-34): a control alone on its line, at either side
    ("/decks", "tablet", 1, "stranded"),
    ("/cards", "laptop", 1, "stranded"),
    ("/decks/42/goldfish", "laptop", 1, "stranded"),
    ("/decks/42", "fold-600", 2, "stranded"),
    ("/watchlist", "phone", 1, "stranded"),
    ("/history/reports/r1", "fold-600", 2, "stranded"),
    ("/precons", "fold-720", 2, "stranded"),
    # ... and the places the widened check found beyond the review's list
    ("/decks/42", "tablet", 2, "stranded"),
    ("/collection?view=grid", "tablet", 2, "stranded"),
    ("/decks/42/settings", "fold-673", 1, "stranded"),
    ("/install?for=chatgpt", "tablet", 1, "stranded"),
    # P2.3 (IR-38): a row's action drawn as its bare chevron (a table under 38em) still in a button box
    ("/watchlist", "fold-600", 1, "chevron-box"),
    ("/history", "fold-600", 1, "chevron-box"),
    # P3 (IR-39): folder names clamped beside empty columns; the address cut in its copy box; the
    # package box's selects squeezed to a few letters
    ("/decks", "laptop", 1, "squeezed"),
    ("/install", "phone", 1, "copy-cut"),
    ("/install", "fold-600", 2, "copy-cut"),
    ("/decks/42#pkgbox", "fold-600", 2, "squeezed"),
    # P4.3 (IR-40): Select's icon touching its words at 200%
    ("/decks/42", "fold-673", 2, "icon-touch"),
    # P5 (IR-41): the proposal side panel's answer box pinned over its notice at 200%
    ("/proposals/PENDING", "laptop", 2, "pinned-box"),
    ("/proposals/PENDING", "desktop", 2, "pinned-box"),
    # P6 (IR-42): the report's buttons on two lines; one tile stretched under three
    ("/history/reports/r1", "phone", 1, "two-line-btn"),
    ("/collection", "laptop", 2, "lone-tile"),
    # P7 (IR-43): the Stacks quantity corner over a name; the metrics kind label twice
    ("/decks/42?view=stacks", "fold-600", 2, "badge-cover"),
    ("/admin/metrics", "fold-673", 2, "label-twice"),
    # P8.2 (IR-44): a bare dash as a value (Card models' "—")
    ("/admin/models", "laptop", 1, "bare-dash"),
    # P9.1 (IR-45): Account's rows stacked at 360 px though a one-digit count fits
    ("/account", "phone", 1, "row-stacked"),
    # P10 (IR-46): the purpose line over two lines on a phone
    ("/collection/wants", "phone", 1, "purpose-long"),
    ("/admin/settings", "app", 1, "purpose-long"),
    ("/decks/42/goldfish", "app", 1, "purpose-long"),
]


@pytest.mark.parametrize(("path", "display", "text", "kind"), CASES)
def test_the_pass1_class_is_gone_where_it_was_found(
    server: Server,  # noqa: F811
    path: str,
    display: str,
    text: int,
    kind: str,
) -> None:
    res = _sweep(server, [path], [display], (text,), kinds={kind})
    assert res.errors == [], "\n".join(res.errors)
    assert [f.line() for f in res.findings] == []


# P2.1 (IR-35): the banner's buttons say the same words at 360 px and 1280 px ("Test" on a phone)
BANNER = """() => [...document.querySelectorAll('.banner .controls .primary > *')]
  .filter(e => e.getBoundingClientRect().width > 0).map(e => e.innerText.trim().replace(/\\s+/g, ' '))"""


def test_the_deck_banner_says_the_same_words_on_a_phone_and_a_laptop(server: Server) -> None:  # noqa: F811
    res = _sweep(server, ["/decks/42"], ["phone", "laptop"], (1,), kinds=set(), probe=BANNER)
    words = {p[1]: p[4] for p in res.probes}
    assert res.errors == []
    assert words["phone"] == words["laptop"], words
    assert "Test and play" in words["laptop"], words


# P4.2 (IR-40): the scanner's Photo and Type keep their words at 200% text in the phone app
SCAN_WORDS = """() => [...document.querySelectorAll('.controls .ctl')].map(b => {
  const s = b.querySelector('span'); const r = s && s.getBoundingClientRect();
  return s && getComputedStyle(s).display !== 'none' && r.width > 0 ? s.textContent : ''; })"""


def test_the_scanners_buttons_keep_their_words_at_large_text(server: Server) -> None:  # noqa: F811
    res = _sweep(server, ["/scan"], ["app", "phone"], (2,), kinds=set(), probe=SCAN_WORDS)
    assert res.errors == []
    for p in res.probes:
        assert p[4] == ["Photo", "Type"], p


# P5 (IR-41): at 200% text in the side panel, the answer box never sits over the notice or the
# Deck, Made and Expires rows: each, scrolled into the panel, is the element drawn at its middle
PANEL = """() => {
  const d = document.querySelector('.ui-split.with-panel .ui-drawer'); if (!d) return ['no panel'];
  const bad = [];
  for (const el of d.querySelectorAll('.ui-next, .ui-meta dt, .ui-meta dd')) {
    if (el.closest('.apply')) continue;
    el.scrollIntoView({block: 'center'});
    const r = el.getBoundingClientRect(), at = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    if (!at || !(el === at || el.contains(at) || at.contains(el))) bad.push(el.textContent.trim().slice(0, 30));
  }
  return bad; }"""


def test_the_proposal_panels_answer_box_covers_nothing_at_large_text(server: Server) -> None:  # noqa: F811
    res = _sweep(server, ["/proposals/PENDING"], ["laptop", "desktop"], (2,), kinds=set(), probe=PANEL)
    assert res.errors == []
    assert [p for p in res.probes if p[4]] == []


# P7.2 (IR-43): the deck Text view at 673 px and 200% text: nothing drops under a card's name (the
# set code "CMR" on a line of its own under every card)
TEXT_ROWS = """() => [...document.querySelectorAll('ul.rows > li')].filter(li => li.getBoundingClientRect().height > 0)
  .filter(li => { const n = li.querySelector('.name'); if (!n) return false;
    // taller than its name (wrapped or not) by more than its padding: a piece dropped under it.
    // The mana cost's own line under the name is the narrow list's design (deckpage.py: the name
    // keeps the row's width); the seed has real mana costs since pass-4 item 12, so it is allowed
    const r = li.getBoundingClientRect(), nr = n.getBoundingClientRect(), mc = li.querySelector(':scope > .mc');
    const mh = mc && mc.getBoundingClientRect().top >= nr.bottom - 1 ? mc.getBoundingClientRect().height : 0;
    return r.height - mh > nr.height + parseFloat(getComputedStyle(n).fontSize) * 1.2; })
  .map(li => li.innerText.trim().replace(/\\s+/g, ' ').slice(0, 40))"""


def test_the_text_views_rows_stay_one_line_at_large_text(server: Server) -> None:  # noqa: F811
    res = _sweep(
        server, ["/decks/42?view=text"], ["fold-673", "fold-600"], (2,), kinds=set(), probe=TEXT_ROWS
    )
    assert res.errors == []
    assert [p for p in res.probes if p[4]] == []


# P8.1 (IR-44): every item of the card's menu has its icon (Companion had none while off); the
# copies stepper's − and + are not items
MENU_ICONS = """() => [...document.querySelectorAll('.ctxmenu :is(a,button), .mtgmenu :is(a,button)')]
  .filter(b => b.getBoundingClientRect().width > 0 && b.textContent.trim().length > 1 &&
    !b.querySelector(':scope > svg:not(.on-mark)'))
  .map(b => b.textContent.trim())"""


def test_every_card_menu_item_has_its_icon(server: Server) -> None:  # noqa: F811
    res = _sweep(server, ["/decks/42#cardmenu"], ["laptop", "phone"], (1,), kinds=set(), probe=MENU_ICONS)
    assert res.errors == []
    assert [p for p in res.probes if p[4]] == []


# P9.2 (IR-45): Guided setup's "Steps for" drop-down at 412 px and 200% text: the chevron at the
# row's end, the label over the value, two lines at most
STEPS_FOR = """() => { const s = document.querySelector('details.drop > summary'); if (!s) return 'none';
  const r = s.getBoundingClientRect(), c = s.querySelector('svg').getBoundingClientRect();
  const k = s.querySelector('.sfk').getBoundingClientRect(), v = s.querySelector('.v').getBoundingClientRect();
  return {end: Math.round(r.right - c.right), over: v.top >= k.bottom - 2}; }"""


def test_the_steps_for_drop_down_keeps_its_chevron_at_the_end(server: Server) -> None:  # noqa: F811
    res = _sweep(server, ["/install?for=chatgpt"], ["app", "phone"], (2,), kinds=set(), probe=STEPS_FOR)
    assert res.errors == []
    for p in res.probes:
        assert p[4] != "none", p
        assert p[4]["end"] <= 24, p


# P2.2 (IR-36): every list's sort box is the shared sort piece, named "Sort by"
SORTS = """() => [...document.querySelectorAll('select[name=sort], select[name$=sort]')].map(s => {
  const l = s.id && document.querySelector('label[for="' + s.id + '"]');
  const nm = (s.getAttribute('aria-label') || (l ? l.textContent : '')).trim();
  return (s.closest('.g.sort, .ui-sort') ? '' : 'outside the sort piece ') + (nm === 'Sort by' ? '' : 'named "' + nm + '"'); })
  .filter(Boolean)"""


def test_every_lists_sort_box_is_the_shared_sort_piece(server: Server) -> None:  # noqa: F811
    pages = ["/binder?show=all", "/watchlist", "/decks", "/cards", "/search", "/precons", "/collection"]
    res = _sweep(server, pages, ["laptop"], (1,), kinds=set(), probe=SORTS)
    assert res.errors == []
    assert {p[0] for p in res.probes} == set(pages)
    assert [(p[0], p[4]) for p in res.probes if p[4]] == []
