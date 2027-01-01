from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest

from mtg_gateway.config import MANAGED_SETTINGS

from .test_cardsearch_browser import CATALOG, _chromium
from .test_editor_browser import _link
from .test_suggest_browser import Server
from .waits import frame, open_page, settled, sized

pytest.importorskip("playwright")

LOCKED = frozenset(
    {"deck_sync_minutes"} | {k for k, spec in MANAGED_SETTINGS.items() if spec.group == "backups"}
)

SPLIT_WORDS = """(sel) => {
  const out = [];
  for (const el of document.querySelectorAll(sel)) {
    const walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    for (let n = walk.nextNode(); n; n = walk.nextNode()) {
      for (const m of n.nodeValue.matchAll(/[A-Za-z]+/g)) {
        const r = document.createRange();
        r.setStart(n, m.index); r.setEnd(n, m.index + m[0].length);
        if (new Set([...r.getClientRects()].map(x => Math.round(x.top))).size > 1) out.push(m[0]);
      }
    }
  }
  return out;
}"""

ROWS = """() => [...document.querySelectorAll('.set-row')].filter(r => r.getClientRects().length).map(r => {
  const box = e => { if (!e) return null; const b = e.getBoundingClientRect();
    return {x: b.left, y: b.top, r: b.right, b: b.bottom, w: b.width, h: b.height}; };
  const name = r.querySelector('.set-label'), words = document.createRange();
  words.selectNodeContents(name);
  return {row: box(r), sw: r.classList.contains('sw'), wide: r.classList.contains('wide-word'),
    text: box(r.querySelector('.set-text')), ctl: box(r.querySelector('.set-ctl')),
    name: box(name), line: box({getBoundingClientRect: () => words.getClientRects()[0]}),
    help: box(r.querySelector('.set-help')), pill: box(r.querySelector('.set-sw')),
    labels: [...r.querySelectorAll('.sl .ui-lbl')].map(box),
    choices: box(r.querySelector('.set-choices')), number: !!r.querySelector('.set-ctl > .ui-unit'),
    reset: !!r.querySelector('.reset'), key: name.textContent.trim()};
})"""


@pytest.fixture(scope="module")
def chromium() -> Iterator[Any]:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        yield browser
        browser.close()


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Server, str]]:
    server = Server(
        tmp_path_factory.mktemp("settings"),
        admin_group="mtg-admins",
        deck_sync_minutes=60,
        env_set=LOCKED,
    )
    server.sf.catalog = CATALOG
    server.app.state.gateway.scan.names.set_names(CATALOG)
    server.start()
    try:
        sid = _link(server)
        server.db.upsert_user(
            "user-1",
            email="alice@example.test",
            name="Alice",
            preferred_username="alice",
            groups=["mtg-admins"],
        )
        yield server, sid
    finally:
        server.stop()


@contextmanager
def settings(
    chromium: Any, site: tuple[Server, str], width: int, px: int = 14, scripts: bool = True
) -> Iterator[Any]:
    server, sid = site
    ctx = chromium.new_context(
        viewport={"width": width, "height": 900}, has_touch=width < 600, java_script_enabled=scripts
    )
    ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
    page = ctx.new_page()
    try:
        open_page(page, f"{server.base}/admin/settings")
        page.evaluate(
            sized(f"document.documentElement.style.setProperty('font-size', '{px}px', 'important')")
        )
        page.evaluate("document.querySelectorAll('details').forEach(d => d.open = true)")
        if scripts:
            frame(page)
            settled(page)
            frame(page)
        yield page
    finally:
        ctx.close()


def test_the_group_chips_stay_one_scrolling_row(chromium: Any, site: tuple[Server, str]) -> None:
    with settings(chromium, site, 360, 28) as page:
        tops = page.evaluate(
            "[...document.querySelectorAll('.set-nav a')].map(a => Math.round(a.getBoundingClientRect().top))"
        )
    assert len(tops) > 5
    assert len(set(tops)) == 1, tops


def test_a_folded_heading_keeps_its_words_whole_at_very_large_text_without_scripts(
    chromium: Any, site: tuple[Server, str]
) -> None:
    with settings(chromium, site, 320, 48, scripts=False) as page:
        assert page.locator(".set-group .sum h2").count()
        assert page.evaluate(SPLIT_WORDS, ".set-group .sum h2") == []


def test_the_stack_labels_wrap_inside_their_group_and_row_on_a_narrow_phone_at_large_text(
    chromium: Any, site: tuple[Server, str]
) -> None:
    outside = """() => [...document.querySelectorAll('.set-group .gh .ui-lbl, .set-row .sl .ui-lbl')]
      .map(l => { const words = document.createRange(); words.selectNodeContents(l);
        const right = Math.max(l.getBoundingClientRect().right,
          ...[...words.getClientRects()].map(x => x.right));
        return [l.textContent.trim(), l.closest('.gh') ? 'group' : 'row',
          right - l.closest('.gh, .set-row').getBoundingClientRect().right]; })"""
    with settings(chromium, site, 280, 28) as page:
        labels = page.evaluate(outside)
    assert {kind for _, kind, _ in labels} == {"group", "row"}
    assert [x for x in labels if x[2] > 0.5] == []


def test_the_space_beside_a_choices_words_does_not_grow_with_the_text_on_a_phone(
    chromium: Any, site: tuple[Server, str]
) -> None:
    beside = """() => [...document.querySelectorAll('.set-choices label')].map(l => {
      const tick = l.querySelector('input').getBoundingClientRect(), words = document.createRange();
      words.setStartAfter(l.querySelector('input')); words.setEndAfter(l.lastChild);
      const text = Math.min(...[...words.getClientRects()].filter(x => x.width > 0).map(x => x.left));
      return [tick.left - l.getBoundingClientRect().left, text - tick.right];
    })"""
    with settings(chromium, site, 320, 14) as page:
        normal = page.evaluate(beside)
    with settings(chromium, site, 320, 28) as page:
        large = page.evaluate(beside)
    assert normal and len(normal) == len(large)
    for (side, gap), (side_large, gap_large) in zip(normal, large, strict=True):
        assert side_large <= side + 0.5 and gap_large <= gap + 0.5, (normal[0], large[0])


def test_a_number_box_is_narrower_than_a_list_so_its_name_gets_the_room(
    chromium: Any, site: tuple[Server, str]
) -> None:
    with settings(chromium, site, 900) as page:
        rows = page.evaluate(ROWS)
    numbers = [r["ctl"]["w"] for r in rows if r["number"]]
    others = [r["ctl"]["w"] for r in rows if not (r["number"] or r["sw"] or r["choices"])]
    assert numbers and others
    assert max(numbers) < min(others) - 40, (numbers, others)


def test_a_list_of_choices_takes_the_whole_width_under_its_name(
    chromium: Any, site: tuple[Server, str]
) -> None:
    with settings(chromium, site, 900) as page:
        rows = [r for r in page.evaluate(ROWS) if r["choices"]]
    assert rows
    for r in rows:
        assert r["choices"]["w"] > 0.97 * r["row"]["w"], r
        assert r["choices"]["y"] >= r["name"]["b"], r


def test_a_settings_labels_sit_on_their_own_line_under_its_name(
    chromium: Any, site: tuple[Server, str]
) -> None:
    with settings(chromium, site, 900) as page:
        rows = [r for r in page.evaluate(ROWS) if r["labels"]]
    assert len(rows) > 5
    assert [r["key"] for r in rows if min(x["y"] for x in r["labels"]) < r["name"]["b"] - 1] == []


def test_a_value_held_by_the_stack_is_greyed_but_reads_at_four_and_a_half_to_one(
    chromium: Any, site: tuple[Server, str]
) -> None:
    ratios = """() => {
      const rgb = s => s.match(/[\\d.]+/g).map(Number);
      const lum = c => c.slice(0, 3).map(v => { v /= 255;
        return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; })
        .reduce((t, v, i) => t + v * [.2126, .7152, .0722][i], 0);
      const behind = e => { for (; e; e = e.parentElement) {
        const c = rgb(getComputedStyle(e).backgroundColor); if (c[3] !== 0) return c; } return [0, 0, 0]; };
      return [...document.querySelectorAll('.set-row.locked input[type=number], .set-row.locked .msel-btn')]
        .filter(e => e.getClientRects().length).map(e => {
          let shown = 1; for (let n = e; n; n = n.parentElement) shown *= +getComputedStyle(n).opacity;
          const under = behind(e.parentElement), cs = getComputedStyle(e);
          const mix = c => c.slice(0, 3).map((v, i) => v * shown + under[i] * (1 - shown));
          const a = lum(mix(rgb(cs.webkitTextFillColor))), b = lum(mix(behind(e)));
          return (Math.max(a, b) + .05) / (Math.min(a, b) + .05);
        });
    }"""
    with settings(chromium, site, 900) as page:
        got = page.evaluate(ratios)
    assert len(got) >= 3
    assert min(got) >= 4.5, got


def test_a_forms_save_ends_its_row_with_any_note_before_it(chromium: Any, site: tuple[Server, str]) -> None:
    with settings(chromium, site, 900) as page:
        got = page.evaluate(
            "[...document.querySelectorAll('.set-save')].filter(s => s.querySelector('button')).map(s => {"
            " const b = s.querySelector('button').getBoundingClientRect(), h = s.querySelector('.ui-hint');"
            " return [s.getBoundingClientRect().right - b.right,"
            " h ? b.left - h.getBoundingClientRect().left : 1]; })"
        )
    assert len(got) > 5
    assert [g for g in got if abs(g[0]) > 1 or g[1] <= 0] == []


def test_a_long_save_label_wraps_inside_its_row_on_a_phone(chromium: Any, site: tuple[Server, str]) -> None:
    with settings(chromium, site, 360, 28) as page:
        got = page.evaluate(
            "[...document.querySelectorAll('.set-save button')].map(e => {"
            " const b = e.getBoundingClientRect(), s = e.closest('.set-save').getBoundingClientRect();"
            " return [e.textContent.trim(), b.left - s.left, s.right - b.right]; })"
        )
    assert len(got) > 5
    assert [g for g in got if g[1] < -0.5 or g[2] < -0.5] == []


def test_rows_stack_by_the_forms_own_text_size_so_large_text_never_crowds_the_words(
    chromium: Any, site: tuple[Server, str]
) -> None:
    def stacked(width: int, px: int) -> list[bool]:
        with settings(chromium, site, width, px) as page:
            rows = page.evaluate(ROWS)
        return [r["ctl"]["y"] >= r["text"]["b"] - 1 for r in rows if not (r["sw"] or r["choices"])]

    assert not any(stacked(1320, 14))
    large = stacked(1320, 28)
    assert large and all(large)


def narrow_switches(chromium: Any, site: tuple[Server, str]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for width in (420, 440, 480):
        with settings(chromium, site, width, 28) as page:
            found += [r for r in page.evaluate(ROWS) if r["sw"] and not r["reset"]]
    return found


def test_in_a_narrow_form_a_switch_floats_level_with_the_first_line_of_its_name(
    chromium: Any, site: tuple[Server, str]
) -> None:
    rows = [r for r in narrow_switches(chromium, site) if not r["wide"]]
    assert rows
    for r in rows:
        middle = r["pill"]["y"] + r["pill"]["h"] / 2
        assert abs(middle - (r["line"]["y"] + r["line"]["h"] / 2)) <= 2.5, r
        assert r["ctl"]["r"] == pytest.approx(r["row"]["r"], abs=1), r
        assert r["help"] is None or r["help"]["x"] == pytest.approx(r["row"]["x"], abs=1), r


def test_a_name_of_many_lines_keeps_its_switch_on_its_first_line_and_the_help_below(
    chromium: Any, site: tuple[Server, str]
) -> None:
    rows = narrow_switches(chromium, site)
    assert [r["key"] for r in rows if r["wide"]] == []
    many = [r for r in rows if r["help"] and r["name"]["h"] > 2.5 * r["line"]["h"]]
    assert many, rows
    for r in many:
        assert r["pill"]["y"] < r["line"]["b"], r
        assert r["pill"]["x"] >= r["line"]["r"], r
        assert r["help"]["y"] >= r["name"]["b"] - 1, r
        assert r["ctl"]["r"] == pytest.approx(r["row"]["r"], abs=1), r
