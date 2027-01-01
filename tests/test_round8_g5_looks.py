from __future__ import annotations

import copy
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from . import test_kept_binder_hub_browser as hub
from .test_binder_release3 import _tags
from .test_collection_page_browser import _seed as seed_binder
from .test_kept_binder_hub_browser import chromium  # noqa: F401
from .ui_matrix import DISPLAYS
from .waits import frame, open_page, settled

pytest.importorskip("playwright")

LONG = "Asmoranomardicadaistinaculdacar"
BY_WIDTH = {d.width: d for d in DISPLAYS if d.key != "fold-cover"}


def _opener(chromium: Any, s: Any, sid: str) -> Callable[..., Any]:  # noqa: F811
    @contextmanager
    def at(path: str, width: int, *, zoom: int = 100) -> Iterator[Any]:
        ctx = chromium.new_context(**BY_WIDTH[width].context())
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": s.base}])
        ctx.route("https://**", lambda r: r.fulfill(content_type="image/png", body=hub.PNG))
        if zoom != 100:
            ctx.add_init_script(
                "addEventListener('DOMContentLoaded', () => "
                f"document.documentElement.style.setProperty('font-size', '{zoom * 0.14}px', 'important'))"
            )
        page = ctx.new_page()
        try:
            open_page(page, f"{s.base}{path}")
            settled(page)
            frame(page)
            yield page
        finally:
            ctx.close()

    return at


def _watch(s: Any, names: list[str]) -> None:
    with s.db.tx() as c:
        for i, name in enumerate(names):
            c.execute(
                "INSERT INTO watch_cards (id, sub, name, set_code, collector_number, finish, scryfall_id, "
                "created_at) VALUES (?, 'user-1', ?, 'cmm', ?, 'nonfoil', ?, 0)",
                (f"w{i}", name, str(1234 + i), f"id-{i}"),
            )
            for d in range(1, 4):
                c.execute(
                    "INSERT INTO price_points (scryfall_id, day, usd) VALUES (?, date('now', ?), ?)",
                    (f"id-{i}", f"-{d} day", 1234.5 + d),
                )


@pytest.fixture(scope="module")
def site(
    chromium: Any,  # noqa: F811
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[Callable[..., Any]]:
    tmp: Path = tmp_path_factory.mktemp("looks")
    s = hub.build(tmp)
    tags = _tags(SimpleNamespace(ark=s.ark), "Trade binder", "Keep")
    seed_binder(s, 7)
    rows = list(s.ark.collections["alice"].values())
    rows[1]["tags"] = list(tags.values())
    rows[3]["card"] = copy.deepcopy(rows[3]["card"])
    rows[3]["card"]["oracleCard"]["name"] = LONG
    with hub.serving(s):
        sid = hub.sign_in(s)
        _watch(s, [f"{LONG} Vol", "Sol Ring", "Opt"])
        yield _opener(chromium, s, sid)


def _rects(page: Any, selector: str) -> list[dict[str, float]]:
    return page.evaluate(
        "s => [...document.querySelectorAll(s)].map(e => e.getBoundingClientRect().toJSON())"
        ".filter(r => r.width && r.height)",
        selector,
    )


def _one(page: Any, selector: str) -> dict[str, float]:
    found = _rects(page, selector)
    assert found, selector
    return found[0]


def _mid(r: dict[str, float]) -> float:
    return (r["top"] + r["bottom"]) / 2


@pytest.mark.parametrize(
    ("width", "zoom"), [(360, 100), (412, 100), (800, 200), (834, 200), (884, 200), (940, 200), (984, 200)]
)
def test_r37_a_long_card_name_keeps_its_word_and_the_buttons_go_below(
    site: Any, width: int, zoom: int
) -> None:
    with site("/watchlist", width, zoom=zoom) as page:
        lines = page.evaluate(
            """word => {
              const all = [...document.querySelectorAll('.w-t .title .t a')];
              const n = all.find(x => x.textContent.includes(word)).firstChild;
              const r = document.createRange(), at = n.data.indexOf(word);
              r.setStart(n, at); r.setEnd(n, at + word.length);
              return [new Set([...r.getClientRects()].map(x => Math.round(x.top))).size,
                document.documentElement.scrollWidth - innerWidth];
            }""",
            LONG,
        )
        assert lines == [1, 0]


def test_r246_the_change_has_the_same_size_on_a_computer_as_on_a_tablet(site: Any) -> None:
    sizes = []
    for width in (1280, 1920, 834):
        with site("/watchlist", width, zoom=200) as page:
            sizes.append(
                page.evaluate(
                    "getComputedStyle(document.querySelector('.w-t .tr:not(.group) .chgs')).fontSize"
                )
            )
    assert len(set(sizes)) == 1, sizes


@pytest.mark.parametrize("width", [600, 673, 720, 834, 984])
def test_r242_card_size_stands_beside_its_switch(site: Any, width: int) -> None:
    with site("/watchlist", width) as page:
        gap = page.evaluate(
            """() => {
              const box = document.querySelector('.w-secacts > .w-size'), kids = [...box.children];
              const range = document.createRange(); range.selectNodeContents(kids[0]);
              return kids[kids.length - 1].getBoundingClientRect().left - range.getBoundingClientRect().right;
            }"""
        )
        assert 0 <= gap <= 16


@pytest.mark.parametrize("width", [360, 412])
def test_r249_the_tick_stands_right_under_the_picture_in_every_row(site: Any, width: int) -> None:
    with site("/watchlist", width, zoom=200) as page:
        gaps = page.evaluate(
            """() => [...document.querySelectorAll('.w-t .tr:not(.group)')]
              .filter(r => r.querySelector(':scope > label.chk')).map(r => {
                const t = r.querySelector(':scope > label.chk').getBoundingClientRect();
                const p = r.querySelector('.pic, .ph, img').getBoundingClientRect();
                return Math.round(t.top - p.bottom); })"""
        )
        assert len(gaps) >= 3 and max(gaps) - min(gaps) <= 1 and max(gaps) <= 24, gaps


def test_r245_the_watchlist_search_keeps_room_for_its_words(site: Any) -> None:
    with site("/watchlist", 600) as page:
        assert _one(page, ".ui-tools.w-top .search")["width"] >= 168


@pytest.mark.parametrize("width", [360, 1280])
def test_r237_the_alert_fields_keep_room_under_their_divider(site: Any, width: int) -> None:
    with site("/binder/settings", width) as page:
        rooms = page.evaluate(
            """() => [...document.querySelectorAll('.bn-set .bn-fields > * + *')].map(e =>
              e.firstElementChild.getBoundingClientRect().top - e.getBoundingClientRect().top)"""
        )
        assert rooms and min(rooms) >= 8, rooms


@pytest.mark.parametrize("width", [412, 600])
def test_r239_every_binder_tag_shows_its_color_on_a_line_of_its_own(site: Any, width: int) -> None:
    with site("/lists/btags", width) as page:
        below = page.evaluate(
            """() => [...document.querySelectorAll('.lp-tagc')].map(e =>
              e.querySelector('.sm-only').getBoundingClientRect().top
                >= e.querySelector('.t').getBoundingClientRect().bottom - 2)"""
        )
        assert below == [True, True]


@pytest.mark.parametrize(("width", "zoom"), [(673, 200), (720, 200)])
def test_r244_the_picture_of_a_new_custom_card_has_its_words_beside_it(
    site: Any, width: int, zoom: int
) -> None:
    with site("/lists/custom?new=1", width, zoom=zoom) as page:
        pic = _one(page, "#cc-box [data-crop]")
        button = _one(page, "#cc-box .lp-pick")
        assert button["left"] >= pic["right"] and button["top"] < pic["bottom"]


@pytest.mark.parametrize("width", [600, 673])
def test_r540_power_toughness_and_loyalty_share_a_row(site: Any, width: int) -> None:
    with site("/lists/custom?new=1", width, zoom=200) as page:
        row = _rects(page, "#cc-box .lp-three:not(.lp-types) > *")
        assert len(row) == 3 and max(r["top"] for r in row) - min(r["top"] for r in row) < 2


def test_r238_the_collector_number_is_written_out(site: Any) -> None:
    for path in ("/lists/custom?new=1", "/watchlist?box=add"):
        with site(path, 360) as page:
            text = page.content()
            assert "Collector no" not in text and "Collector number" in text


@pytest.mark.parametrize(("width", "zoom"), [(1280, 200), (600, 100), (360, 100)])
def test_r576_set_code_and_collector_number_share_a_row_where_they_fit(
    site: Any, width: int, zoom: int
) -> None:
    with site("/watchlist?box=add", width, zoom=zoom) as page:
        a, b = _one(page, "#w-set"), _one(page, "#w-cn")
        assert abs(a["bottom"] - b["bottom"]) < 2 and b["left"] >= a["right"]


@pytest.mark.parametrize("box", ["defaults", "alerts"])
def test_r543_the_currency_line_keeps_away_from_the_field_above(site: Any, box: str) -> None:
    with site(f"/watchlist?box={box}", 360) as page:
        gaps = page.evaluate(
            """() => [...document.querySelectorAll('.mtgbox .body .af + p')]
              .filter(p => p.offsetHeight).map(p => {
              const f = [...p.previousElementSibling.querySelectorAll('input')].pop();
              return p.getBoundingClientRect().top - f.getBoundingClientRect().bottom; })"""
        )
        assert gaps and min(gaps) >= 9, gaps


def test_r573_r581_the_binder_boxes_stand_like_the_ones_of_the_watchlist(site: Any) -> None:
    tops = []
    for path, box in (("/binder?box=newlist", "#bn-newlist"), ("/watchlist?box=newlist", "#w-newlist")):
        with site(path, 600, zoom=200) as page:
            body, label = _one(page, f"{box} .body"), _one(page, f"{box} .body label")
            tops.append(label["top"] - body["top"])
            assert page.locator(f"{box} button[type=submit]").last.inner_text().strip() == "Create list"
    assert abs(tops[0] - tops[1]) < 2, tops


def test_r541_the_words_of_a_template_switch_keep_away_from_the_dividers(site: Any) -> None:
    with site("/lists/templates?new=1", 360, zoom=200) as page:
        rooms = page.evaluate(
            """() => [...document.querySelectorAll('.lp-switches .lp-switch')]
              .filter(e => e.offsetHeight).map(e => {
              const r = document.createRange(); r.selectNodeContents(e.lastElementChild);
              const t = r.getBoundingClientRect(), b = e.getBoundingClientRect();
              return Math.min(t.top - b.top, b.bottom - t.bottom); })"""
        )
        assert rooms and min(rooms) >= 8, rooms


LIST_ROWS = """() => [...document.querySelectorAll('ul.colllist > li.row')].map(r => {
  const box = s => {
    const e = [...r.querySelectorAll(s)].find(x => x.offsetHeight);
    return e ? e.getBoundingClientRect().toJSON() : null;
  };
  const words = document.createRange();
  words.selectNodeContents(r.querySelector('.name'));
  return {row: box('.cardc'), all: r.getBoundingClientRect().toJSON(), pic: box('.thumb'),
    dots: box('.kebab'), minus: box('.ui-step button'), line: box('.smline, .sub'), copies: box('.qc .cl'),
    tags: box('.tagrow'), long: words.getBoundingClientRect().width};
})"""


@pytest.mark.parametrize("width", [360, 412, 600])
def test_r201_the_picture_and_the_copies_stand_alike_with_and_without_tags(site: Any, width: int) -> None:
    with site("/collection?view=list", width) as page:
        rows = page.evaluate(LIST_ROWS)
        assert [bool(r["tags"]) for r in rows].count(True) == 1
        tops = [r["pic"]["top"] - r["all"]["top"] for r in rows[1:]]
        gaps = [r["minus"]["top"] - r["line"]["bottom"] for r in rows]
        assert max(tops) - min(tops) < 1.5, tops
        assert max(gaps) - min(gaps) < 1.5 and min(gaps) >= 4, gaps


@pytest.mark.parametrize("width", [360, 412, 600, 984, 1280])
def test_r224_the_words_under_a_card_start_where_its_picture_starts(site: Any, width: int) -> None:
    with site("/collection?view=list", width, zoom=200) as page:
        rows = page.evaluate(LIST_ROWS)
        assert {round(r["pic"]["left"] - r["row"]["left"]) for r in rows} == {0}


def test_r198_the_title_card_stands_over_its_column(site: Any) -> None:
    with site("/collection?view=list", 1280) as page:
        first = page.evaluate(
            """() => {
              const r = document.createRange();
              r.selectNodeContents(document.querySelector('ul.colllist > .th > *'));
              return r.getBoundingClientRect().left;
            }"""
        )
        assert abs(first - page.evaluate(LIST_ROWS)[0]["pic"]["left"]) < 1.5


@pytest.mark.parametrize("width", [360, 412, 600, 673])
def test_r200_the_dots_stand_beside_a_short_name(site: Any, width: int) -> None:
    with site("/collection?view=list", width) as page:
        for r in page.evaluate(LIST_ROWS):
            if r["long"] < 130:
                assert r["dots"]["top"] < r["row"]["bottom"] - 8, r


@pytest.mark.parametrize("width", [360, 412])
def test_r223_dots_beside_the_copies_are_level_with_plus_and_minus(site: Any, width: int) -> None:
    with site("/collection?view=list", width, zoom=200) as page:
        below = [r for r in page.evaluate(LIST_ROWS) if r["dots"]["top"] >= r["row"]["bottom"] - 8]
        assert below
        assert max(abs(_mid(r["dots"]) - _mid(r["minus"])) for r in below) < 2, below


@pytest.mark.parametrize(("width", "zoom"), [(360, 100), (800, 200)])
def test_r512_the_tags_keep_away_from_the_line_above(site: Any, width: int, zoom: int) -> None:
    with site("/collection", width, zoom=zoom) as page:
        page.locator("ul.collgrid input[name=sel], ul.colllist input[name=sel]").first.evaluate(
            "t => t.click()"
        )
        page.locator("[data-box-open*=tags]").first.evaluate("b => b.click()")
        gaps = page.evaluate(
            """() => [...document.querySelectorAll('.mtgbox .tagline.ticks')]
              .filter(t => t.offsetHeight).map(t => {
              const r = document.createRange();
              r.selectNodeContents(t.previousElementSibling);
              return t.getBoundingClientRect().top - r.getBoundingClientRect().bottom;
            })"""
        )
        assert gaps and min(gaps) >= 8 * zoom / 100, gaps


def test_r521_the_note_of_the_name_stands_right_under_its_field(site: Any) -> None:
    with site("/collection?add=1", 673, zoom=200) as page:
        above, below = page.evaluate(
            """() => {
              const form = document.querySelector('#col-addform'), input = form.querySelector('[name=name]');
              const note = [...form.querySelectorAll('p')].find(p => p.offsetHeight
                && p.getBoundingClientRect().top >= input.getBoundingClientRect().bottom - 1);
              const n = note.getBoundingClientRect();
              const next = [...form.querySelectorAll('label')].filter(l => l.offsetHeight)
                .map(l => l.getBoundingClientRect().top).filter(t => t >= n.bottom - 1)
                .sort((a, b) => a - b)[0];
              return [n.top - input.getBoundingClientRect().bottom, next - n.bottom];
            }"""
        )
        assert above < below, (above, below)


def test_r217_set_and_condition_stay_close_beside_the_dots(site: Any) -> None:
    for width in (673, 834, 940):
        with site("/collection?view=grid", width, zoom=200) as page:
            jumps = page.evaluate(
                """() => [...document.querySelectorAll('ul.collgrid .ty')]
                  .filter(e => e.offsetHeight).map(e => {
                  const r = document.createRange();
                  r.selectNodeContents(e);
                  const tops = [...new Set([...r.getClientRects()].filter(x => x.width > 1)
                    .map(x => Math.round(x.top)))].sort((a, b) => a - b);
                  const line = parseFloat(getComputedStyle(e).fontSize);
                  return Math.max(0, ...tops.slice(1).map((t, i) => t - tops[i])) / line;
                })"""
            )
            assert jumps and max(jumps) < 1.8, (width, jumps)


def test_r539_a_lone_count_has_no_full_stop(site: Any) -> None:
    with site("/binder?show=all", 600) as page:
        page.locator(".bn-tick").first.evaluate("t => t.click()")
        for kind, box in (("alerts", "bn-alerts"), ("list", "bn-list")):
            page.locator(f"[data-bulk={kind}]").evaluate("b => b.click()")
            text = page.locator(f"#{box}").inner_text()
            assert "1 card selected" in text and "1 card selected." not in text, text
            page.keyboard.press("Escape")
